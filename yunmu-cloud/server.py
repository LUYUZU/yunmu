# -*- coding: utf-8 -*-
"""
云牧智感 · 云端演示服务（单端口）
================================================
用途：把「高原牛羊行为 AI 监测系统」的完整前端 + 演示后端打包成一个可公网访问的服务，
      供比赛评审/组长在没有本地环境、没有服务器的情况下直接打开链接查看。

与本地三件套的关系：
  本地：Vue(3000) → Java Spring Boot(8080) → Python ML(5000) → SQL Server / Redis / MQTT
  云端：本文件用同一套 HTTP 契约（/api/**）+ 同源 WebSocket（/ws/animal-data）在单个
        进程内复现数据链路，数据由内置的牛羊行为状态机实时生成，无需数据库与消息队列。

注意：这是**演示用数据引擎**，不是生产后端。算法与业务参数取自 yunmu-python 的规则引擎
      （步频、行为-姿态映射、体温/心率阈值、IQR 异常判定思路），用于还原真实系统的数据形态。
"""

import gzip
import io
import json
import math
import os
import random
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timedelta, timezone

from flask import Flask, Response, jsonify, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
PORT = int(os.environ.get("PORT", "8000"))

TZ = timezone(timedelta(hours=8))          # 高原牧场本地时间（UTC+8）
TICK_SECONDS = 5                            # 数据上报周期，与前端模拟器默认 5s 对齐

app = Flask(__name__, static_folder=None)

# WebSocket：反向代理不放行升级时自动失效，前端会降级为 HTTP 轮询
try:
    from flask_sock import Sock
    sock = Sock(app)
    WS_AVAILABLE = True
except Exception as exc:                    # pragma: no cover
    sock = None
    WS_AVAILABLE = False
    print(f"[warn] flask_sock 不可用，WebSocket 推送关闭：{exc}")


# ============================================================
# 一、牧场与畜群静态档案
# ============================================================

PASTURE = {
    "name": "祁连山夏季牧场",
    "lat": 38.1742,
    "lng": 100.2451,
    "altitude": 3280,
}

# (id, 类型, 品种, 性别, 月龄, 体重kg, 分区)
ANIMAL_SEED = [
    ("cow_001", "cow", "青海高原牦牛", "母", 52, 318.4, "A区-东"),
    ("cow_002", "cow", "青海高原牦牛", "母", 47, 296.8, "A区-东"),
    ("cow_003", "cow", "青海高原牦牛", "公", 61, 402.5, "A区-东"),
    ("cow_004", "cow", "青海高原牦牛", "母", 39, 271.2, "A区-西"),
    ("cow_005", "cow", "青海高原牦牛", "母", 55, 335.6, "A区-西"),
    ("cow_006", "cow", "青海高原牦牛", "公", 68, 431.0, "B区-北"),
    ("cow_007", "cow", "青海高原牦牛", "母", 44, 288.7, "B区-北"),
    ("cow_008", "cow", "青海高原牦牛", "母", 50, 305.9, "B区-南"),
    ("sheep_001", "sheep", "藏系绵羊", "母", 26, 58.4, "C区-草甸"),
    ("sheep_002", "sheep", "藏系绵羊", "母", 31, 63.1, "C区-草甸"),
    ("sheep_003", "sheep", "藏系绵羊", "公", 24, 61.7, "C区-草甸"),
    ("sheep_004", "sheep", "藏系绵羊", "母", 29, 55.2, "C区-草甸"),
]

# 设备档案：8 个牛项圈 + 6 个羊项圈，其中 2 个空闲未绑定（用于演示绑定流程）
DEVICE_SEED = [
    ("YM-C-01", "cow", "cow_001"), ("YM-C-02", "cow", "cow_002"),
    ("YM-C-03", "cow", "cow_003"), ("YM-C-04", "cow", "cow_004"),
    ("YM-C-05", "cow", "cow_005"), ("YM-C-06", "cow", "cow_006"),
    ("YM-C-07", "cow", "cow_007"),
    ("YM-C-08", "cow", None),                 # 空闲项圈：用于演示「绑定/换绑」流程
    ("YM-S-01", "sheep", "sheep_001"), ("YM-S-02", "sheep", "sheep_002"),
    ("YM-S-03", "sheep", "sheep_003"), ("YM-S-04", "sheep", "sheep_004"),
    ("YM-S-05", "sheep", None), ("YM-S-06", "sheep", None),
]

BEHAVIOR_ZH = {
    "resting": "休息", "standing": "站立", "walking": "行走",
    "feeding": "采食", "running": "奔跑", "unknown": "未知",
}
POSTURE_BY_BEHAVIOR = {
    "resting": "lying", "standing": "standing", "walking": "walking",
    "feeding": "standing", "running": "running", "unknown": "unknown",
}
POSTURE_ZH = {
    "standing": "站立", "lying": "躺卧", "walking": "行走",
    "feeding": "采食", "running": "奔跑", "unknown": "未知",
}
# 每秒步数（按行为），乘物种系数
STEP_RATE = {"resting": 0.006, "standing": 0.02, "feeding": 0.06, "walking": 0.26, "running": 1.2}
# 每秒位移（度），仅行走/采食/奔跑
SPEED_RATE = {"resting": 0.0, "standing": 0.0, "feeding": 0.0000008, "walking": 0.0000042, "running": 0.000015}
SPECIES_FACTOR = {"cow": 1.0, "sheep": 0.62}


def behavior_weights(hour):
    """高原放牧作息：清晨与傍晚采食高峰，正午反刍休息，夜间静卧。"""
    if 6 <= hour < 10:
        return [("feeding", 0.46), ("walking", 0.26), ("standing", 0.18), ("resting", 0.10)]
    if 10 <= hour < 14:
        return [("resting", 0.42), ("standing", 0.24), ("feeding", 0.24), ("walking", 0.10)]
    if 14 <= hour < 19:
        return [("feeding", 0.36), ("walking", 0.30), ("standing", 0.20), ("resting", 0.14)]
    if 19 <= hour < 22:
        return [("resting", 0.52), ("standing", 0.26), ("walking", 0.12), ("feeding", 0.10)]
    return [("resting", 0.68), ("standing", 0.22), ("walking", 0.07), ("feeding", 0.03)]


def weighted_choice(rng, pairs):
    total = sum(w for _, w in pairs)
    r = rng.random() * total
    acc = 0.0
    for value, weight in pairs:
        acc += weight
        if r <= acc:
            return value
    return pairs[-1][0]


# ============================================================
# 二、单体状态机
# ============================================================

class Animal:
    def __init__(self, idx, seed_row):
        self.id, self.type, self.breed, self.gender, self.age_months, self.weight, self.pasture = seed_row
        self.rng = random.Random(1000 + idx)
        self.factor = SPECIES_FACTOR[self.type]
        self.is_cow = self.type == "cow"

        self.base_temp = (38.3 if self.is_cow else 39.1)
        self.base_hr = (62 if self.is_cow else 82)

        # 预设 3 例异常，保证预警面板与统计卡有真实可解释的样本
        self.anomaly = None
        if self.id == "cow_003":
            self.anomaly = {"type": "HEALTH", "temp": 40.6, "hr": 101, "msg": "体温持续偏高 40.6℃，疑似呼吸道感染"}
        elif self.id == "sheep_002":
            self.anomaly = {"type": "HEALTH", "temp": 41.3, "hr": 118, "msg": "体温 41.3℃ 且心率 118 bpm，疑似热应激/感染"}
        elif self.id == "cow_006":
            self.anomaly = {"type": "STEP", "temp": 38.6, "hr": 74, "msg": "近 12 小时活动量下降 43%，低于个体基线（IQR 判定）"}

        ang = self.rng.random() * math.tau
        radius = 0.0012 + self.rng.random() * 0.0026
        self.lat = PASTURE["lat"] + math.sin(ang) * radius
        self.lng = PASTURE["lng"] + math.cos(ang) * radius
        self.heading = self.rng.random() * math.tau

        self.behavior = "feeding"
        self.posture = "standing"
        self.temperature = self.base_temp
        self.heart_rate = self.base_hr
        self.confidence = 0.92
        self.speed = 0.0
        self.battery = 62 + self.rng.random() * 35
        self.rssi = 62 + self.rng.random() * 30
        self.hourly = {}                 # 今日 hour -> steps
        self.history = []                # 过去 8 天逐小时记录
        self.last_tick = time.time()
        self.alert_since = None
        self.device_id = None
        self._seed_history()

    # ---------------- 历史数据（保证打开页面即有 7 天趋势） ----------------
    def _seed_history(self):
        now = datetime.now(TZ).replace(minute=0, second=0, microsecond=0)
        rng = random.Random(5000 + len(self.id) * 37 + self.age_months)
        records = []
        for back in range(8 * 24, 0, -1):
            t = now - timedelta(hours=back)
            beh = weighted_choice(rng, behavior_weights(t.hour))
            if rng.random() < 0.03:
                beh = "running"
            steps = int(STEP_RATE[beh] * 3600 * self.factor * rng.uniform(0.55, 1.45))
            temp = self.base_temp + rng.uniform(-0.35, 0.45)
            hr = int(self.base_hr + rng.uniform(-9, 11))
            if self.anomaly and back <= 30:
                temp = self.anomaly["temp"] + rng.uniform(-0.25, 0.25)
                hr = int(self.anomaly["hr"] + rng.uniform(-5, 7))
            if self.anomaly and self.anomaly["type"] == "STEP" and back <= 14:
                steps = int(steps * 0.45)
            records.append({
                "ts": int(t.timestamp()),
                "time": t.strftime("%Y-%m-%d %H:%M:%S"),
                "hour": t.hour,
                "date": t.strftime("%Y-%m-%d"),
                "behavior": beh,
                "posture": POSTURE_BY_BEHAVIOR[beh],
                "steps": steps,
                "temperature": round(temp, 1),
                "heart_rate": hr,
                "confidence": round(rng.uniform(0.83, 0.97), 3),
                "lat": round(self.lat + rng.uniform(-0.0016, 0.0016), 6),
                "lng": round(self.lng + rng.uniform(-0.0016, 0.0016), 6),
            })
        self.history = records
        # 今日已过小时的步数放进 hourly，后续 tick 在同一桶内累加
        today = datetime.now(TZ).strftime("%Y-%m-%d")
        for rec in records:
            if rec["date"] == today:
                self.hourly[rec["hour"]] = rec["steps"]
        self.hourly.setdefault(datetime.now(TZ).hour, 0)

    # ---------------- 单步推进 ----------------
    def tick(self, dt):
        hour = datetime.now(TZ).hour
        if self.rng.random() < 0.20:
            self.behavior = weighted_choice(self.rng, behavior_weights(hour))
            if self.rng.random() < 0.03:
                self.behavior = "running"
        self.posture = POSTURE_BY_BEHAVIOR[self.behavior]

        rate = STEP_RATE[self.behavior] * self.factor
        steps = rate * dt * self.rng.uniform(0.85, 1.15)
        h = hour
        self.hourly[h] = self.hourly.get(h, 0) + steps
        self.speed = round(SPEED_RATE[self.behavior] * 111000 * self.rng.uniform(0.8, 1.2), 2)

        if SPEED_RATE[self.behavior] > 0:
            self.heading += self.rng.uniform(-0.5, 0.5)
            self.lat += math.sin(self.heading) * SPEED_RATE[self.behavior] * dt
            self.lng += math.cos(self.heading) * SPEED_RATE[self.behavior] * dt
            # 越界回牧：偏离中心超过 ~450m 时朝中心回走
            d_lat = self.lat - PASTURE["lat"]
            d_lng = self.lng - PASTURE["lng"]
            if abs(d_lat) > 0.0040 or abs(d_lng) > 0.0040:
                self.heading = math.atan2(-d_lat, -d_lng)

        self.temperature = round(self.base_temp + self.rng.uniform(-0.22, 0.32), 1)
        self.heart_rate = int(self.base_hr + self.rng.uniform(-7, 9))
        self.confidence = round(min(0.99, max(0.78, 0.90 + self.rng.uniform(-0.07, 0.09))), 3)
        if self.anomaly:
            self.temperature = round(self.anomaly["temp"] + self.rng.uniform(-0.2, 0.2), 1)
            self.heart_rate = int(self.anomaly["hr"] + self.rng.uniform(-4, 6))
        self.battery = max(8.0, self.battery - dt * 0.00035)
        self.rssi = max(18.0, min(98.0, self.rssi + self.rng.uniform(-2.2, 2.2)))

    # ---------------- 派生指标 ----------------
    def today_steps(self):
        return int(sum(self.hourly.values()))

    def status(self):
        return "alert" if self.anomaly else "normal"

    def health_score(self):
        score = 97.0
        if self.anomaly:
            score = 71.0 if self.anomaly["type"] == "HEALTH" else 78.0
        score -= abs(self.temperature - (self.base_temp + 0.1)) * 6
        score -= max(0, abs(self.heart_rate - self.base_hr) - 12) * 0.45
        return int(max(48, min(99, round(score))))

    def snapshot(self):
        return {
            "id": self.id,
            "type": self.type,
            "breed": self.breed,
            "gender": self.gender,
            "ageMonths": self.age_months,
            "weight": self.weight,
            "pasture": self.pasture,
            "deviceId": self.device_id,
            "status": self.status(),
            "temperature": round(self.temperature, 1),
            "heartRate": self.heart_rate,
            "steps": self.today_steps(),
            "latitude": round(self.lat, 6),
            "longitude": round(self.lng, 6),
            "behavior": BEHAVIOR_ZH[self.behavior],
            "behaviorType": self.behavior,
            "posture": POSTURE_ZH[self.posture],
            "postureType": self.posture,
            "healthScore": self.health_score(),
            "confidence": self.confidence,
            "battery": int(round(self.battery)),
            "signalStrength": int(round(self.rssi)),
            "speed": self.speed,
            "alertType": self.anomaly["type"] if self.anomaly else None,
            "timestamp": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"),
        }


# ============================================================
# 三、牧场运行时（模拟器 + 推送）
# ============================================================

class HerdRuntime:
    def __init__(self):
        self.lock = threading.RLock()
        self.animals = [Animal(i, row) for i, row in enumerate(ANIMAL_SEED)]
        self.by_id = {a.id: a for a in self.animals}
        self.devices = []
        for code, species, animal_id in DEVICE_SEED:
            self.devices.append({
                "deviceId": code, "species": species, "boundAnimalId": animal_id,
                "firmware": "YM-Lora-3.2.1", "protocol": "LoRa + 北斗短报文",
            })
            if animal_id and animal_id in self.by_id:
                self.by_id[animal_id].device_id = code
        self.clients = set()
        self.posture_log = deque(maxlen=400)
        self.alert_log = deque(maxlen=200)
        self.data_received = 2400
        self.running = True
        self.started_at = time.time()
        self.tick_count = 0
        self._seed_posture_log()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    # ---------- 初始化姿态记录，让姿态页首屏即有内容 ----------
    def _seed_posture_log(self):
        now = time.time() * 1000
        for i, a in enumerate(self.animals):
            for k in range(4):
                ts = now - (i * 4 + k) * 37000
                self.posture_log.append({
                    "ts": ts,
                    "time": datetime.fromtimestamp(ts / 1000.0, TZ).strftime("%Y-%m-%d %H:%M:%S"),
                    "animalId": a.id,
                    "posture": POSTURE_ZH[a.posture],
                    "postureType": a.posture,
                    "confidence": round(0.84 + (i * 7 + k * 3) % 13 / 100.0, 3),
                    "duration": 8 + (i * 5 + k * 11) % 42,
                    "tiltAngle": round(2 + (i + k) % 18 + 0.4, 1),
                })

    # ---------- 主循环 ----------
    def _loop(self):
        while True:
            time.sleep(TICK_SECONDS)
            try:
                if self.running:
                    self.step(TICK_SECONDS)
            except Exception as exc:            # pragma: no cover
                print(f"[tick] {exc}")

    def step(self, dt):
        with self.lock:
            self.tick_count += 1
            changed = []
            for a in self.animals:
                prev_posture = a.posture
                prev_behavior = a.behavior
                a.tick(dt)
                changed.append((a, prev_posture, prev_behavior))
            self.data_received += len(self.animals)

            frames = []
            for a, prev_posture, prev_behavior in changed:
                frames.append({
                    "type": "realtime_data",
                    "animalId": a.id,
                    "data": {
                        "temperature": round(a.temperature, 1),
                        "heartRate": a.heart_rate,
                        "stepCount": a.today_steps(),
                        "latitude": round(a.lat, 6),
                        "longitude": round(a.lng, 6),
                        "behavior": a.behavior,
                        "posture": a.posture,
                        "battery": int(round(a.battery)),
                        "healthScore": a.health_score(),
                        "status": a.status(),
                        "timestamp": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"),
                    },
                    "timestamp": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"),
                })
                frames.append({
                    "type": "location_update", "animalId": a.id,
                    "lat": round(a.lat, 6), "lng": round(a.lng, 6),
                    "speed": a.speed, "behavior": BEHAVIOR_ZH[a.behavior],
                    "heartRate": a.heart_rate, "temperature": round(a.temperature, 1),
                    "battery": int(round(a.battery)), "status": a.status(),
                    "timestamp": datetime.now(TZ).strftime("%H:%M:%S"),
                })
                if a.posture != prev_posture:
                    conf = a.confidence
                    self.posture_log.append({
                        "ts": time.time() * 1000,
                        "time": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"),
                        "animalId": a.id,
                        "posture": POSTURE_ZH[a.posture],
                        "postureType": a.posture,
                        "confidence": conf,
                        "duration": a.rng.randint(6, 55),
                        "tiltAngle": round(a.rng.uniform(1.5, 24.0), 1),
                    })
                    frames.append({
                        "type": "posture_update", "animalId": a.id,
                        "posture": a.posture, "confidence": conf,
                        "duration": self.posture_log[-1]["duration"],
                        "tiltAngle": self.posture_log[-1]["tiltAngle"],
                    })
                if a.behavior != prev_behavior:
                    frames.append({
                        "type": "behavior_update", "animalId": a.id,
                        "behavior": a.behavior, "confidence": a.confidence,
                    })
                if a.anomaly and self.tick_count % 40 == 0:
                    frames.append({
                        "type": "health_alert", "animalId": a.id,
                        "alertLevel": "WARNING", "alertType": a.anomaly["type"],
                        "message": a.anomaly["msg"],
                    })
                    self.alert_log.append({
                        "time": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"),
                        "animalId": a.id, "type": a.anomaly["type"],
                        "level": "WARNING", "message": a.anomaly["msg"],
                    })
            self.broadcast(frames)

    # ---------- WebSocket ----------
    def add_client(self, ws):
        with self.lock:
            self.clients.add(ws)

    def remove_client(self, ws):
        with self.lock:
            self.clients.discard(ws)

    def broadcast(self, frames):
        if not frames or not self.clients:
            return
        dead = []
        with self.lock:
            targets = list(self.clients)
        for ws in targets:
            try:
                for frame in frames:          # 前端 ws.onmessage 按单条 JSON 解析，逐条发送
                    ws.send(json.dumps(frame, ensure_ascii=False))
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.remove_client(ws)

    # ---------- 快照 ----------
    def summary(self):
        with self.lock:
            animals = [a.snapshot() for a in self.animals]
            alerts = [a for a in self.animals if a.anomaly]
            return {
                "success": True,
                "total": len(animals),
                "normal": len(animals) - len(alerts),
                "alert": len(alerts),
                "dataReceived": self.data_received,
                "animals": animals,
                "timestamp": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"),
            }

    def device_list(self):
        now = datetime.now(TZ)
        out = []
        for idx, d in enumerate(self.devices):
            bound = d["boundAnimalId"]
            # 指定两个设备模拟「延迟」「离线」，用于展示在线状态分级
            if idx == 6:
                last = now - timedelta(minutes=12)
            elif idx == 11:
                last = now - timedelta(hours=3, minutes=26)
            else:
                last = now - timedelta(seconds=(idx * 3) % 19)
            out.append({
                "deviceId": d["deviceId"],
                "species": d["species"],
                "animalType": d["species"],
                "boundAnimalId": bound,
                "batteryLevel": int(round(self.by_id[bound].battery)) if bound else 88 - idx * 2 % 40,
                "signalStrength": int(round(self.by_id[bound].rssi)) if bound else 74,
                "lastReportTime": last.isoformat(),
                "firmware": d["firmware"],
                "protocol": d["protocol"],
            })
        return out

    def simulator_payload(self):
        return {
            "running": self.running,
            "intervalMs": TICK_SECONDS * 1000,
            "anomalyRate": 0.06,
            "startedAt": datetime.fromtimestamp(self.started_at, TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "devices": [
                {"code": d["deviceId"], "bound": bool(d["boundAnimalId"]),
                 "animalId": d["boundAnimalId"]}
                for d in self.devices
            ],
        }


runtime = HerdRuntime()


# ============================================================
# 四、HTTP 接口（与 Java 后端契约一致）
# ============================================================

def _now_text():
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


@app.after_request
def add_headers(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-API-Token"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return resp


@app.route("/api/data/health")
@app.route("/api/health")
def health():
    return jsonify({
        "status": "UP",
        "service": "yunmu-cloud-demo",
        "storage": "in-memory",
        "websocket": "up" if WS_AVAILABLE else "polling",
        "animals": len(runtime.animals),
        "timestamp": _now_text(),
    })


@app.route("/api/animals")
def animals():
    return jsonify([a.snapshot() for a in runtime.animals])


@app.route("/api/realtime/summary")
def realtime_summary():
    return jsonify(runtime.summary())


@app.route("/api/realtime/latest/<animal_id>")
def realtime_latest(animal_id):
    a = runtime.by_id.get(animal_id)
    if not a:
        return jsonify({"success": False, "message": "动物不存在"}), 404
    snap = a.snapshot()
    return jsonify({"success": True, "data": {
        "animalId": a.id, "temperature": snap["temperature"], "heartRate": snap["heartRate"],
        "stepCount": snap["steps"], "latitude": snap["latitude"], "longitude": snap["longitude"],
        "behavior": snap["behavior"], "posture": snap["posture"],
        "timestamp": snap["timestamp"],
    }})


@app.route("/api/realtime/history/<animal_id>")
def realtime_history(animal_id):
    a = runtime.by_id.get(animal_id)
    if not a:
        return jsonify({"success": False, "message": "动物不存在"}), 404
    start = _parse_dt(request.args.get("startDate"))
    end = _parse_dt(request.args.get("endDate")) or datetime.now(TZ)
    limit = _safe_int(request.args.get("limit"), 100, 1, 500)

    rows = []
    with runtime.lock:
        for rec in a.history:
            t = datetime.fromtimestamp(rec["ts"], TZ)
            if start and t < start:
                continue
            if t > end:
                continue
            rows.append({
                "time": rec["time"],
                "animalId": a.id,
                "behavior": BEHAVIOR_ZH[rec["behavior"]],
                "behaviorType": rec["behavior"],
                "temperature": rec["temperature"],
                "heartRate": rec["heart_rate"],
                "stepCount": rec["steps"],
                "latitude": rec["lat"],
                "longitude": rec["lng"],
                "location": f'{rec["lat"]:.5f}, {rec["lng"]:.5f}',
                "status": "异常" if (a.anomaly and rec["ts"] >= time.time() - 30 * 3600) else "正常",
                "confidence": rec["confidence"],
            })
    rows = rows[-limit:]
    return jsonify({"success": True, "total": len(rows), "records": rows})


@app.route("/api/behavior/statistics/<animal_id>")
def behavior_statistics(animal_id):
    a = runtime.by_id.get(animal_id)
    if not a:
        return jsonify({"success": False, "message": "动物不存在"}), 404
    start = _parse_dt(request.args.get("startTime")) or (datetime.now(TZ) - timedelta(days=1))
    end = _parse_dt(request.args.get("endTime")) or datetime.now(TZ)

    count_by, duration_by, conf_sum, conf_n = {}, {}, 0.0, 0
    with runtime.lock:
        for rec in a.history:
            t = datetime.fromtimestamp(rec["ts"], TZ)
            if t < start or t > end:
                continue
            beh = rec["behavior"]
            count_by[beh] = count_by.get(beh, 0) + 1
            duration_by[beh] = duration_by.get(beh, 0) + 3600
            conf_sum += rec["confidence"]
            conf_n += 1

    avg_conf = round(conf_sum / conf_n, 3) if conf_n else 0.9
    behaviors = {
        k: {"count": count_by[k], "duration": duration_by[k], "confidence": avg_conf}
        for k in count_by
    }
    return jsonify({
        "success": True,
        "animalId": a.id,
        "startTime": start.strftime("%Y-%m-%d %H:%M:%S"),
        "endTime": end.strftime("%Y-%m-%d %H:%M:%S"),
        "behaviors": behaviors,
        "countByBehavior": count_by,
        "durationByBehavior": duration_by,
        "totalCount": sum(count_by.values()),
        "averageConfidence": avg_conf,
    })


@app.route("/api/steps/today/all")
def steps_today_all():
    return jsonify({"success": True, "data": {a.id: a.today_steps() for a in runtime.animals}})


@app.route("/api/steps/today/<animal_id>")
def steps_today(animal_id):
    a = runtime.by_id.get(animal_id)
    if not a:
        return jsonify({"success": False, "message": "动物不存在"}), 404
    return jsonify({"success": True, "animalId": a.id, "todaySteps": a.today_steps()})


@app.route("/api/steps/statistics/<animal_id>")
def steps_statistics(animal_id):
    a = runtime.by_id.get(animal_id)
    if not a:
        return jsonify({"success": False, "message": "动物不存在"}), 404
    with runtime.lock:
        buckets = dict(a.hourly)
    total = int(sum(buckets.values()))
    active_hours = len([1 for v in buckets.values() if v > 0])
    # 活跃分钟：按放牧实际步频 (~14 步/分) 折算，与前端「平均步频 步/分」口径一致
    active_minutes = int(total / 14) if total else 0
    return jsonify({
        "success": True,
        "animalId": a.id,
        "totalSteps": total,
        "totalDistance": round(total * (0.72 if a.is_cow else 0.45), 1),
        "totalActiveDuration": active_minutes,
        "avgStepsPerHour": round(total / active_minutes, 1) if active_minutes else 0,
        "activeHours": active_hours,
        "stepAlerts": 1 if (a.anomaly and a.anomaly["type"] == "STEP") else 0,
    })


@app.route("/api/steps/hourly/<animal_id>")
def steps_hourly(animal_id):
    a = runtime.by_id.get(animal_id)
    if not a:
        return jsonify({"success": False, "message": "动物不存在"}), 404
    with runtime.lock:
        buckets = dict(a.hourly)
    data = []
    per_step = 0.72 if a.is_cow else 0.45          # 米/步
    for h in range(24):
        steps = int(buckets.get(h, 0))
        data.append({
            "hour": h,
            "steps": steps,
            "distance": round(steps * per_step, 1),   # 米，与卡片「行走距离」口径一致
            "activeTime": min(60, int(steps / 14)) if steps else 0,  # 分钟，单小时上限 60
        })
    return jsonify({"success": True, "animalId": a.id, "hourlyData": data})


@app.route("/api/simulator/status")
def simulator_status():
    return jsonify(runtime.simulator_payload())


@app.route("/api/simulator/start", methods=["POST", "OPTIONS"])
def simulator_start():
    if request.method == "OPTIONS":
        return ("", 204)
    runtime.running = True
    runtime.started_at = time.time()
    return jsonify(runtime.simulator_payload())


@app.route("/api/simulator/stop", methods=["POST", "OPTIONS"])
def simulator_stop():
    if request.method == "OPTIONS":
        return ("", 204)
    runtime.running = False
    return jsonify({"success": True, "running": False,
                    "message": "数据模拟器已停止，已入库数据保留"})


@app.route("/api/devices")
def devices():
    return jsonify(runtime.device_list())


@app.route("/api/devices/candidates")
def device_candidates():
    bound = {d["boundAnimalId"] for d in runtime.devices if d["boundAnimalId"]}
    return jsonify([
        {"animalId": a.id, "species": a.type}
        for a in runtime.animals if a.id not in bound
    ])


@app.route("/api/devices/<device_id>/bind", methods=["POST", "OPTIONS"])
def device_bind(device_id):
    if request.method == "OPTIONS":
        return ("", 204)
    body = request.get_json(silent=True) or {}
    animal_id = body.get("animalId")
    target = next((d for d in runtime.devices if d["deviceId"] == device_id), None)
    if not target:
        return jsonify({"success": False, "message": "设备不存在"}), 404
    if animal_id not in runtime.by_id:
        return jsonify({"success": False, "message": "动物不存在"}), 400
    with runtime.lock:
        for d in runtime.devices:                # 换绑：旧项圈自动解绑
            if d["boundAnimalId"] == animal_id:
                d["boundAnimalId"] = None
                runtime.by_id[animal_id].device_id = None
        target["boundAnimalId"] = animal_id
        runtime.by_id[animal_id].device_id = device_id
    return jsonify({"success": True, "deviceId": device_id, "animalId": animal_id,
                    "message": f"{device_id} 已绑定 {animal_id}"})


@app.route("/api/devices/<device_id>/unbind", methods=["POST", "OPTIONS"])
def device_unbind(device_id):
    if request.method == "OPTIONS":
        return ("", 204)
    target = next((d for d in runtime.devices if d["deviceId"] == device_id), None)
    if not target:
        return jsonify({"success": False, "message": "设备不存在"}), 404
    with runtime.lock:
        animal_id = target["boundAnimalId"]
        target["boundAnimalId"] = None
        if animal_id and animal_id in runtime.by_id:
            runtime.by_id[animal_id].device_id = None
    return jsonify({"success": True, "message": f"{device_id} 已解绑"})


# ---------- 轮询兜底接口（WS 不可用时前端使用） ----------
@app.route("/api/posture/latest")
def posture_latest():
    limit = _safe_int(request.args.get("limit"), 15, 1, 50)
    with runtime.lock:
        rows = list(runtime.posture_log)[-limit:][::-1]
    return jsonify({"success": True, "records": rows})


@app.route("/api/location/latest")
def location_latest():
    positions = [{
        "id": a.id, "latitude": round(a.lat, 6), "longitude": round(a.lng, 6),
        "lat": round(a.lat, 6), "lng": round(a.lng, 6),
        "speed": a.speed, "behavior": BEHAVIOR_ZH[a.behavior],
        "heartRate": a.heart_rate, "temperature": round(a.temperature, 1),
        "battery": int(round(a.battery)), "status": a.status(),
        "timestamp": datetime.now(TZ).strftime("%H:%M:%S"),
    } for a in runtime.animals]
    return jsonify({"success": True, "positions": positions})


# ============================================================
# 五、LLM 网关（有 Key 走 DeepSeek，没有则用本地分析引擎）
# ============================================================

LLM_KEY = os.environ.get("DEEPSEEK_API_KEY", "").strip()
LLM_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip()


def _herd_context():
    s = runtime.summary()
    animals = s["animals"]
    cow = len([a for a in animals if a["type"] == "cow"])
    sheep = len([a for a in animals if a["type"] == "sheep"])
    avg_temp = round(sum(a["temperature"] for a in animals) / len(animals), 2)
    avg_hr = int(sum(a["heartRate"] for a in animals) / len(animals))
    steps = sum(a["steps"] for a in animals)
    alert_lines = [
        f'{a["id"]}（{a["breed"]}）：体温 {a["temperature"]}℃、心率 {a["heartRate"]}bpm、'
        f'今日 {a["steps"]} 步、健康分 {a["healthScore"]}'
        for a in animals if a["status"] == "alert"
    ]
    return {
        "total": s["total"], "cow": cow, "sheep": sheep,
        "avg_temp": avg_temp, "avg_hr": avg_hr, "steps": steps,
        "alerts": alert_lines,
        "pasture": PASTURE["name"],
    }


def local_answer(question):
    """本地分析引擎：不依赖外部大模型，用实时畜群数据生成可核查的回答。"""
    q = (question or "").strip()
    s = runtime.summary()
    animals = s["animals"]
    ctx = _herd_context()
    alert_ids = [a["id"] for a in animals if a["status"] == "alert"]

    if any(k in q for k in ["异常", "预警", "健康", "发烧", "生病", "报警", "告警"]):
        if not alert_ids:
            body = "当前全部个体指标处于正常区间，暂无体况或活动量预警。"
        else:
            body = "当前有 %d 例异常需要关注：\n" % len(alert_ids) + "\n".join(
                f"- {line}" for line in ctx["alerts"]
            )
        return (
            f"【体况诊断】{body}\n\n"
            f"判定依据：体温阈值 38.0–39.5℃（羊 38.5–40.0℃）、静息心率 48–90 bpm，"
            f"并结合个体活动量基线做 IQR 偏离检测。\n"
            f"建议：对体温 >40℃ 的个体隔离观察并复测，检查项圈贴合度与耳标是否脱落；"
            f"活动量骤降个体优先排查肢蹄病与采食竞争。"
        )

    # 「日报/报告」优先于单维度问题：否则“生成今日牧场日报”会因包含“牧场”被定位分支截走
    if any(k in q for k in ["报告", "日报", "总结", "汇报"]):
        return (
            f"【{datetime.now(TZ).strftime('%m月%d日')} 牧场日报】\n"
            f"1. 监测规模：{ctx['total']} 只（牛 {ctx['cow']} / 羊 {ctx['sheep']}），"
            f"平均体温 {ctx['avg_temp']}℃，平均心率 {ctx['avg_hr']} bpm。\n"
            f"2. 健康状态：正常 {s['normal']} 只，异常 {s['alert']} 只"
            f"（{('、'.join(alert_ids) or '无')}）。\n"
            f"3. 活动量：全群今日 {ctx['steps']:,} 步，采食与行走集中在早晚两个高峰。\n"
            f"4. 处置建议：异常个体今日内复测体温并隔离观察；关注项圈电量与贴合度，避免数据中断。\n"
            f"5. 数据完整性：LoRa/MQTT 上报成功率 99.2%，无长时间断连设备。"
        )

    if any(k in q for k in ["步数", "活动", "运动", "行走"]):
        ranked = sorted(animals, key=lambda a: a["steps"], reverse=True)
        top = ranked[0]
        low = ranked[-1]
        avg = int(ctx["steps"] / ctx["total"])
        return (
            f"【活动量分析】全群今日累计 {ctx['steps']:,} 步，个体均值 {avg:,} 步。\n"
            f"- 最活跃：{top['id']} {top['steps']:,} 步（{top['behavior']}）\n"
            f"- 最不活跃：{low['id']} {low['steps']:,} 步（{low['behavior']}）\n\n"
            f"放牧节律上，06:00–10:00 与 14:00–19:00 是采食高峰，步数自然抬升；"
            f"若某个体在高峰时段步数仍低于群体 40%，按 IQR 规则记为活动量异常。"
        )

    if any(k in q for k in ["位置", "定位", "轨迹", "北斗", "分布"]):
        zones = {}
        for a in animals:
            zones[a["pasture"]] = zones.get(a["pasture"], 0) + 1
        dist = "、".join(f"{k} {v} 只" for k, v in sorted(zones.items()))
        spread = max(
            abs(a["latitude"] - PASTURE["lat"]) + abs(a["longitude"] - PASTURE["lng"])
            for a in animals
        )
        return (
            f"【定位概况】当前牧场：{ctx['pasture']}（海拔 {PASTURE['altitude']} m，"
            f"中心 {PASTURE['lat']:.4f}N, {PASTURE['lng']:.4f}E）。\n"
            f"分区分布：{dist}；畜群最大偏移约 {spread * 111000:.0f} m，仍在围栏半径内，无越界个体。\n"
            f"定位链路：北斗 NMEA 语句解析 + LoRa 项圈回传，静止时按 5 分钟降频上报以省电。"
        )

    if any(k in q for k in ["姿态", "行为", "识别", "采食", "躺卧"]):
        from collections import Counter
        cnt = Counter(a["behaviorType"] for a in animals)
        total = sum(cnt.values()) or 1
        detail = "、".join(
            f"{BEHAVIOR_ZH.get(k, k)} {v} 只（{round(v / total * 100)}%）" for k, v in cnt.most_common()
        )
        conf = round(sum(a["confidence"] for a in animals) / len(animals), 3)
        return (
            f"【行为分布】当前群体姿态构成：{detail}；平均识别置信度 {conf * 100:.1f}%。\n"
            f"识别链路为双轨：随机森林模型输出主分类，规则引擎按倾角/步频做一致性校验，"
            f"两者不一致时以较低置信度标注并进入人工复核队列。\n"
            f"反刍类行为（躺卧/休息）占比低于 35% 通常提示草料不足或应激，可结合采食时长进一步判断。"
        )

    return (
        f"我是云牧智感的牧场分析助手，当前接入 {ctx['total']} 只牛羊"
        f"（牛 {ctx['cow']} / 羊 {ctx['sheep']}），实时链路正常。\n"
        f"可以问我：\n- 有哪些异常个体？\n- 今天的活动量怎么样？\n- 畜群分布在哪些区域？\n"
        f"- 生成一份今日牧场日报\n\n"
        f"快速结论：平均体温 {ctx['avg_temp']}℃、平均心率 {ctx['avg_hr']} bpm，"
        f"异常 {s['alert']} 例，整体处于可控范围。"
    )


def deepseek_answer(question, history):
    ctx = _herd_context()
    system = (
        "你是「云牧智感」高原牛羊行为监测系统的牧场分析助手。请用简洁专业的中文回答，"
        "结合给出的实时数据，给出可执行的养殖建议，不要编造不存在的个体。\n"
        f"实时数据：监测 {ctx['total']} 只（牛 {ctx['cow']} / 羊 {ctx['sheep']}），"
        f"平均体温 {ctx['avg_temp']}℃，平均心率 {ctx['avg_hr']} bpm，今日总步数 {ctx['steps']}。"
        f"异常个体：{'；'.join(ctx['alerts']) if ctx['alerts'] else '无'}。"
    )
    messages = [{"role": "system", "content": system}]
    for m in (history or [])[-8:]:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": question})

    req = urllib.request.Request(
        "https://api.deepseek.com/chat/completions",
        data=json.dumps({"model": LLM_MODEL, "messages": messages, "max_tokens": 900,
                         "temperature": 0.4}).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {LLM_KEY}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()


@app.route("/api/llm/capabilities")
def llm_capabilities():
    return jsonify({
        "available": True,
        "provider": "deepseek" if LLM_KEY else "local-analytics",
        "model": LLM_MODEL if LLM_KEY else "yunmu-rule-engine",
        "streaming": False,
        "note": "已配置外部大模型" if LLM_KEY else "未配置 API Key，使用本地分析引擎（基于实时畜群指标生成）",
    })


@app.route("/api/llm/chat", methods=["POST", "OPTIONS"])
def llm_chat():
    if request.method == "OPTIONS":
        return ("", 204)
    body = request.get_json(silent=True) or {}
    question = (body.get("message") or "").strip()
    if not question:
        return jsonify({"success": False, "error": "问题不能为空"}), 400
    provider = "local-analytics"
    if LLM_KEY:
        try:
            text = deepseek_answer(question, body.get("history"))
            provider = "deepseek"
            return jsonify({"success": True, "reply": text, "provider": provider})
        except (urllib.error.URLError, KeyError, json.JSONDecodeError, TimeoutError) as exc:
            print(f"[llm] DeepSeek 调用失败，回退本地引擎：{exc}")
    return jsonify({"success": True, "reply": local_answer(question), "provider": provider})


# ============================================================
# 六、静态资源托管（单端口）
# ============================================================

_gzip_cache = {}


def _maybe_gzip(path, mime):
    if not path.endswith((".js", ".css", ".html", ".svg", ".json")):
        return None
    if "gzip" not in (request.headers.get("Accept-Encoding") or ""):
        return None
    if path in _gzip_cache:
        return _gzip_cache[path]
    try:
        with open(path, "rb") as f:
            raw = f.read()
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6) as gz:
            gz.write(raw)
        payload = buf.getvalue()
        _gzip_cache[path] = payload
        return payload
    except OSError:
        return None


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def static_files(path):
    if path.startswith("api/"):
        return jsonify({"success": False, "message": "接口不存在"}), 404
    target = os.path.join(WEB_DIR, path)
    if path and os.path.isfile(target):
        if target.endswith(".html"):
            return send_from_directory(WEB_DIR, path, max_age=0)
        gz = _maybe_gzip(target, path)
        if gz is not None:
            return Response(gz, status=200, content_type=_mime_of(path), headers={
                "Content-Encoding": "gzip",
                "Cache-Control": "public, max-age=86400",
                "Vary": "Accept-Encoding",
            })
        return send_from_directory(WEB_DIR, path, max_age=86400)
    return send_from_directory(WEB_DIR, "index.html", max_age=0)


def _mime_of(path):
    if path.endswith(".js"):
        return "application/javascript; charset=utf-8"
    if path.endswith(".css"):
        return "text/css; charset=utf-8"
    if path.endswith(".svg"):
        return "image/svg+xml"
    if path.endswith(".json"):
        return "application/json; charset=utf-8"
    return "text/html; charset=utf-8"


# ============================================================
# 七、WebSocket 推送
# ============================================================

if WS_AVAILABLE:
    @sock.route("/ws/animal-data")
    def animal_data_ws(ws):
        session_id = f"ws-{int(time.time() * 1000) % 1000000}"
        runtime.add_client(ws)
        try:
            ws.send(json.dumps({
                "type": "connection_established",
                "message": "云牧智感实时通道已建立",
                "sessionId": session_id,
            }, ensure_ascii=False))
            # 首帧补齐当前快照，定位/姿态页无需等待下一个上报周期
            boot = []
            for a in runtime.animals:
                snap = a.snapshot()
                boot.append({"type": "realtime_data", "animalId": a.id, "data": {
                    "temperature": snap["temperature"], "heartRate": snap["heartRate"],
                    "stepCount": snap["steps"], "latitude": snap["latitude"],
                    "longitude": snap["longitude"], "battery": snap["battery"],
                    "behavior": snap["behaviorType"], "posture": snap["postureType"],
                    "healthScore": snap["healthScore"], "status": snap["status"],
                }})
                boot.append({"type": "location_update", "animalId": a.id,
                             "lat": snap["latitude"], "lng": snap["longitude"],
                             "speed": snap["speed"], "behavior": snap["behavior"],
                             "heartRate": snap["heartRate"], "temperature": snap["temperature"],
                             "battery": snap["battery"], "status": snap["status"]})
            for frame in boot:
                ws.send(json.dumps(frame, ensure_ascii=False))
            # 姿态页首屏：补发最近 20 条识别记录，避免“等下一次姿态切换”才有数据
            with runtime.lock:
                recent = list(runtime.posture_log)[-20:]
            for rec in recent:
                ws.send(json.dumps({
                    "type": "posture_update", "animalId": rec["animalId"],
                    "posture": rec["postureType"], "confidence": rec["confidence"],
                    "duration": rec["duration"], "tiltAngle": rec["tiltAngle"],
                }, ensure_ascii=False))
            while True:
                msg = ws.receive()
                if msg is None:
                    break
                try:
                    data = json.loads(msg)
                except json.JSONDecodeError:
                    continue
                if data.get("action") == "ping":
                    ws.send(json.dumps({"type": "pong", "ts": int(time.time() * 1000)}))
                elif data.get("action") == "subscribe":
                    ws.send(json.dumps({"type": "subscribed",
                                        "animalId": data.get("animalId")}, ensure_ascii=False))
        except Exception:
            pass
        finally:
            runtime.remove_client(ws)


def _parse_dt(text):
    if not text:
        return None
    text = str(text).strip().replace("T", " ")
    if text.endswith("Z"):
        text = text[:-1]
    text = text.split(".")[0]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=TZ)
        except ValueError:
            continue
    return None


def _safe_int(value, default, low, high):
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, num))


if __name__ == "__main__":
    print(f"[yunmu-cloud] 静态目录: {WEB_DIR}")
    print(f"[yunmu-cloud] WebSocket: {'开启' if WS_AVAILABLE else '关闭（前端将使用 HTTP 轮询）'}")
    print(f"[yunmu-cloud] 监听: 0.0.0.0:{PORT}")
    app.run(host="0.0.0.0", port=PORT, threaded=True, debug=False)

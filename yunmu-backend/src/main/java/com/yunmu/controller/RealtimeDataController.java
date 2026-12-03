package com.yunmu.controller;

import com.yunmu.entity.*;
import com.yunmu.repository.*;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.time.LocalDateTime;
import java.util.*;
import java.util.concurrent.TimeUnit;

/**
 * 实时数据查询接口
 * 供前端在 WebSocket 断线重连后拉取历史状态用
 * 也可在 WebSocket 不可用时作为 HTTP 轮询兜底
 */
@Slf4j
@RestController
@RequestMapping("/api/realtime")
@CrossOrigin(origins = "*")
public class RealtimeDataController {

    private static final String SENSOR_CACHE_PREFIX = "sensor:latest:";
    private static final String LOCATION_CACHE_PREFIX = "location:latest:";
    private static final long CACHE_TTL_SECONDS = 300;

    @Autowired
    private RedisTemplate<String, Object> redisTemplate;

    @Autowired
    private SensorDataRepository sensorDataRepository;

    @Autowired
    private LocationTrackRepository locationTrackRepository;

    @Autowired
    private PostureResultRepository postureResultRepository;

    @Autowired
    private BehaviorResultRepository behaviorResultRepository;

    @Autowired
    private StepCountRepository stepCountRepository;

    @Autowired
    private AnimalRepository animalRepository;

    /**
     * 动物类型统一从档案读取（cattle/sheep），禁止再用 ID 前缀推断
     * 档案缺失时返回空字符串
     */
    private String getAnimalTypeFromArchive(String animalId) {
        if (animalId == null || animalId.isEmpty()) {
            return "";
        }
        try {
            Optional<Animal> animal = animalRepository.findById(animalId);
            if (animal.isPresent() && animal.get().getAnimalType() != null) {
                return animal.get().getAnimalType();
            }
        } catch (Exception e) {
            log.warn("查询动物 {} 档案类型失败: {}", animalId, e.getMessage());
        }
        return "";
    }

    // ============================================================
    // 行为 / 姿态标签与健康分
    // ============================================================

    /** 行为类型中文标签（与 Python 侧、ML 回调 normalizeBehavior 保持同一套英文枚举） */
    private static final Map<String, String> BEHAVIOR_LABELS = Map.of(
            "feeding", "采食",
            "resting", "休息",
            "standing", "站立",
            "walking", "行走",
            "running", "奔跑",
            "lying", "躺卧",
            "unknown", "未知");

    /** 姿态类型中文标签 */
    private static final Map<String, String> POSTURE_LABELS = Map.of(
            "standing", "站立",
            "lying", "躺卧",
            "walking", "行走",
            "running", "奔跑",
            "feeding", "采食",
            "unknown", "未知");

    private String behaviorLabel(String type) {
        if (type == null || type.isEmpty()) {
            return "未知";
        }
        return BEHAVIOR_LABELS.getOrDefault(type, type);
    }

    private String postureLabel(String type) {
        if (type == null || type.isEmpty()) {
            return "未知";
        }
        return POSTURE_LABELS.getOrDefault(type, type);
    }

    /**
     * 基于体温与心率的规则化健康分（0~100）。
     *
     * 说明：这是可解释的阈值扣分规则，不是模型输出，也不构成兽医诊断结论。
     * 正常区间：体温 38.0~39.5℃、心率 40~90 bpm；
     * 轻度偏离扣 10 分，重度偏离扣 25 分。
     */
    private Integer calcHealthScore(Double temperature, Integer heartRate) {
        int score = 100;
        if (temperature != null) {
            if (temperature > 40.5 || temperature < 37.5) {
                score -= 25;
            } else if (temperature > 39.5 || temperature < 38.0) {
                score -= 10;
            }
        }
        if (heartRate != null) {
            if (heartRate > 110 || heartRate < 30) {
                score -= 25;
            } else if (heartRate > 90 || heartRate < 40) {
                score -= 10;
            }
        }
        return Math.max(0, Math.min(100, score));
    }

    // ============================================================
    // 最新传感器数据（优先 Redis 缓存，兜底数据库）
    // ============================================================
    @GetMapping("/latest/{animalId}")
    public ResponseEntity<Map<String, Object>> getLatestSensorData(@PathVariable String animalId) {
        log.debug("查询最新传感器数据: {}", animalId);

        // 1. 尝试从 Redis 缓存获取
        Object cached = redisTemplate.opsForValue().get(SENSOR_CACHE_PREFIX + animalId);
        if (cached instanceof SensorData) {
            SensorData sd = (SensorData) cached;
            return ResponseEntity.ok(Map.of(
                    "success", true,
                    "source", "cache",
                    "data", Map.of(
                            "animalId", sd.getAnimalId(),
                            "temperature", sd.getTemperature(),
                            "heartRate", sd.getHeartRate(),
                            "stepCount", sd.getStepCount(),
                            "latitude", sd.getLatitude(),
                            "longitude", sd.getLongitude(),
                            "timestamp", sd.getTimestamp() != null
                                    ? sd.getTimestamp().toString()
                                    : LocalDateTime.now().toString()
                    )
            ));
        }

        // 2. 兜底：查数据库最新一条
        List<SensorData> dbData = sensorDataRepository.findLatestByAnimalId(animalId, PageRequest.of(0, 1));
        if (!dbData.isEmpty()) {
            SensorData sd = dbData.get(0);
            return ResponseEntity.ok(Map.of(
                    "success", true,
                    "source", "database",
                    "data", Map.of(
                            "animalId", sd.getAnimalId(),
                            "temperature", sd.getTemperature(),
                            "heartRate", sd.getHeartRate(),
                            "stepCount", sd.getStepCount(),
                            "latitude", sd.getLatitude(),
                            "longitude", sd.getLongitude(),
                            "timestamp", sd.getTimestamp() != null
                                    ? sd.getTimestamp().toString()
                                    : LocalDateTime.now().toString()
                    )
            ));
        }

        return ResponseEntity.ok(Map.of(
                "success", false,
                "message", "未找到动物 " + animalId + " 的数据"
        ));
    }

    // ============================================================
    // 获取所有有最新数据的动物摘要
    // ============================================================
    @GetMapping("/summary")
    public ResponseEntity<Map<String, Object>> getAllAnimalsSummary() {
        log.debug("查询所有动物实时摘要");

        // 从数据库获取所有有数据的动物（去重）
        List<SensorData> allLatest = sensorDataRepository.findAllLatestPerAnimal();

        // 批量取「每只动物各自最新的一条姿态 / 行为」，一次性查全，避免逐只查询造成 N+1
        List<String> animalIds = new ArrayList<>();
        for (SensorData sd : allLatest) {
            if (sd.getAnimalId() != null && !sd.getAnimalId().isEmpty()) {
                animalIds.add(sd.getAnimalId());
            }
        }
        Map<String, PostureResult> latestPosture = new HashMap<>();
        Map<String, BehaviorResult> latestBehavior = new HashMap<>();
        if (!animalIds.isEmpty()) {
            try {
                for (PostureResult p : postureResultRepository.findLatestByAnimalIds(animalIds)) {
                    if (p.getAnimalId() != null) {
                        latestPosture.putIfAbsent(p.getAnimalId(), p);
                    }
                }
                for (BehaviorResult b : behaviorResultRepository.findLatestByAnimalIds(animalIds)) {
                    if (b.getAnimalId() != null) {
                        latestBehavior.putIfAbsent(b.getAnimalId(), b);
                    }
                }
            } catch (Exception e) {
                // 行为/姿态属于增强字段，查不到不应让整个摘要接口失败
                log.warn("查询最新行为/姿态失败，摘要将不含行为与姿态: {}", e.getMessage());
            }
        }

        List<Map<String, Object>> animals = new ArrayList<>();
        for (SensorData sd : allLatest) {
            String animalId = sd.getAnimalId();
            Map<String, Object> a = new HashMap<>();
            a.put("id", animalId);
            a.put("type", getAnimalTypeFromArchive(animalId));
            a.put("status", "normal");
            a.put("temperature", sd.getTemperature());
            a.put("heartRate", sd.getHeartRate());
            a.put("steps", sd.getStepCount());
            a.put("latitude", sd.getLatitude());
            a.put("longitude", sd.getLongitude());

            // 最新行为：优先 behavior_results，缺失时用最新姿态兜底（两者都是英文枚举）
            BehaviorResult br = latestBehavior.get(animalId);
            PostureResult pr = latestPosture.get(animalId);
            String behaviorType = br != null && br.getBehaviorType() != null
                    ? br.getBehaviorType()
                    : (pr != null ? pr.getPostureType() : null);
            a.put("behaviorType", behaviorType);
            a.put("behavior", behaviorLabel(behaviorType));
            if (br != null) {
                a.put("behaviorConfidence", br.getConfidenceScore());
                a.put("behaviorTime", br.getStartTime() != null ? br.getStartTime().toString() : null);
            }

            // 最新姿态
            String postureType = pr != null ? pr.getPostureType() : null;
            a.put("postureType", postureType);
            a.put("posture", postureLabel(postureType));
            if (pr != null) {
                a.put("postureConfidence", pr.getConfidenceScore());
            }

            // 健康分（基于体温/心率的可解释阈值规则）
            a.put("healthScore", calcHealthScore(sd.getTemperature(), sd.getHeartRate()));

            // 异常判断：心率越界或体温越界
            boolean abnormal = (sd.getHeartRate() != null && (sd.getHeartRate() > 90 || sd.getHeartRate() < 40))
                    || (sd.getTemperature() != null && (sd.getTemperature() > 39.5 || sd.getTemperature() < 38.0));
            if (abnormal) {
                a.put("status", "alert");
            }

            animals.add(a);
        }

        int alertCount = (int) animals.stream().filter(a -> "alert".equals(a.get("status"))).count();

        return ResponseEntity.ok(Map.of(
                "success", true,
                "total", animals.size(),
                "normal", animals.size() - alertCount,
                "alert", alertCount,
                "animals", animals
        ));
    }

    // ============================================================
    // 最新位置
    // ============================================================
    @GetMapping("/location/{animalId}")
    public ResponseEntity<Map<String, Object>> getLatestLocation(@PathVariable String animalId) {
        log.debug("查询最新位置: {}", animalId);

        Object cached = redisTemplate.opsForValue().get(LOCATION_CACHE_PREFIX + animalId);
        if (cached instanceof LocationTrack) {
            LocationTrack loc = (LocationTrack) cached;
            return ResponseEntity.ok(Map.of(
                    "success", true,
                    "source", "cache",
                    "data", Map.of(
                            "animalId", loc.getAnimalId(),
                            "latitude", loc.getLatitude(),
                            "longitude", loc.getLongitude(),
                            "altitude", loc.getAltitude(),
                            "timestamp", loc.getTimestamp() != null ? loc.getTimestamp().toString() : ""
                    )
            ));
        }

        Optional<LocationTrack> dbLoc = locationTrackRepository.findLatestByAnimalId(animalId);
        if (dbLoc.isPresent()) {
            LocationTrack loc = dbLoc.get();
            return ResponseEntity.ok(Map.of(
                    "success", true,
                    "source", "database",
                    "data", Map.of(
                            "animalId", loc.getAnimalId(),
                            "latitude", loc.getLatitude(),
                            "longitude", loc.getLongitude(),
                            "altitude", loc.getAltitude(),
                            "timestamp", loc.getTimestamp() != null ? loc.getTimestamp().toString() : ""
                    )
            ));
        }

        return ResponseEntity.ok(Map.of("success", false, "message", "未找到位置数据"));
    }

    // ============================================================
    // 最新姿态
    // ============================================================
    @GetMapping("/posture/{animalId}")
    public ResponseEntity<Map<String, Object>> getLatestPosture(@PathVariable String animalId) {
        log.debug("查询最新姿态: {}", animalId);

        PostureResult posture = postureResultRepository.findLatestByAnimalId(animalId);
        if (posture != null) {
            PostureResult p = posture;
            return ResponseEntity.ok(Map.of(
                    "success", true,
                    "data", Map.of(
                            "animalId", p.getAnimalId(),
                            "posture", p.getPostureType(),
                            "confidence", p.getConfidenceScore(),
                            "tiltAngle", p.getTiltAngle(),
                            "timestamp", p.getTimestamp() != null ? p.getTimestamp().toString() : ""
                    )
            ));
        }

        return ResponseEntity.ok(Map.of("success", false, "message", "未找到姿态数据"));
    }

    // ============================================================
    // 传感器历史数据（用于前端数据管理页）
    // ============================================================
    @GetMapping("/history/{animalId}")
    public ResponseEntity<Map<String, Object>> getSensorHistory(
            @PathVariable String animalId,
            @RequestParam(required = false) String startDate,
            @RequestParam(required = false) String endDate,
            @RequestParam(defaultValue = "100") int limit) {

        log.debug("查询历史数据: {} start={} end={} limit={}", animalId, startDate, endDate, limit);

        LocalDateTime end = endDate != null ? LocalDateTime.parse(endDate) : LocalDateTime.now();
        LocalDateTime start = startDate != null ? LocalDateTime.parse(startDate) : end.minusHours(24);

        List<SensorData> history = sensorDataRepository.findByAnimalIdAndTimeRangeOrderByTimestampDesc(
                animalId,
                start.toEpochSecond(java.time.ZoneOffset.ofHours(8)),
                end.toEpochSecond(java.time.ZoneOffset.ofHours(8))
        );

        if (history.size() > limit) {
            history = history.subList(0, limit);
        }

        List<Map<String, Object>> records = new ArrayList<>();
        for (SensorData sd : history) {
            Map<String, Object> r = new HashMap<>();
            r.put("time", sd.getTimestamp() != null ? sd.getTimestamp().toString() : "");
            r.put("animalId", sd.getAnimalId());
            r.put("temperature", sd.getTemperature());
            r.put("heartRate", sd.getHeartRate());
            r.put("stepCount", sd.getStepCount());
            r.put("latitude", sd.getLatitude());
            r.put("longitude", sd.getLongitude());
            r.put("accelX", sd.getAccelX());
            r.put("accelY", sd.getAccelY());
            r.put("accelZ", sd.getAccelZ());
            records.add(r);
        }

        return ResponseEntity.ok(Map.of(
                "success", true,
                "count", records.size(),
                "records", records
        ));
    }
}

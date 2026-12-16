/**
 * WebSocket 客户端 - 云牧智感实时数据推送
 * 负责连接 /ws/animal-data 并处理所有推送消息类型
 */
import { API_CONFIG } from './config.js'
import { getToken } from './auth.js'

let ws = null
let vmRef = null
let reconnectTimer = null
let pingTimer = null
let isManualClose = false

// ============================================================
// 连接入口
// ============================================================
export function connectWebSocket(vm) {
  vmRef = vm
  isManualClose = false
  if (reconnectTimer) clearTimeout(reconnectTimer)
  if (pingTimer) clearInterval(pingTimer)
  if (ws) {
    ws.onclose = null  // 防止触发自动重连
    ws.close()
    ws = null
  }

  const baseWsUrl = API_CONFIG.WS_URL
  // 优先携带登录 JWT；回退到配置的静态 WS_TOKEN；都没有则不携带（后端演示模式放行）
  const wsToken = getToken() || API_CONFIG.WS_TOKEN
  const wsUrl = wsToken
    ? `${baseWsUrl}?token=${encodeURIComponent(wsToken)}`
    : baseWsUrl
  log(vm, 'SYSTEM', `正在连接 WebSocket: ${baseWsUrl}`)

  try {
    ws = new WebSocket(wsUrl)
  } catch (e) {
    log(vm, 'SYSTEM', `WebSocket 创建失败: ${e.message}`)
    scheduleReconnect()
    return
  }

  ws.onopen = () => {
    log(vm, 'SYSTEM', 'WebSocket 连接成功')
    stopPolling()
    // 心跳保活：每 25 秒发一次 ping
    pingTimer = setInterval(() => {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ action: 'ping' }))
      }
    }, 25000)
  }

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data)
      handleMessage(msg)
    } catch (e) {
      log(vm, 'ERROR', `消息解析失败: ${e.message}，原始: ${event.data}`)
    }
  }

  ws.onerror = (event) => {
    log(vm, 'ERROR', 'WebSocket 连接错误')
  }

  ws.onclose = (event) => {
    log(vm, 'SYSTEM', `WebSocket 连接关闭 code=${event.code} reason=${event.reason||'无'}`)
    if (pingTimer) { clearInterval(pingTimer); pingTimer = null }
    if (!isManualClose) scheduleReconnect()
  }
}

// ============================================================
// 断开连接
// ============================================================
export function disconnectWebSocket() {
  isManualClose = true
  stopPolling()
  if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null }
  if (pingTimer) { clearInterval(pingTimer); pingTimer = null }
  if (ws) { ws.close(); ws = null }
  vmRef = null
}

// ============================================================
// 重连调度（指数退避，最大 30 秒）
// ============================================================
let reconnectAttempts = 0
function scheduleReconnect() {
  if (isManualClose) return
  if (reconnectTimer) clearTimeout(reconnectTimer)
  const delay = Math.min(3000 * Math.pow(1.5, reconnectAttempts), 30000)
  reconnectAttempts++
  log(vmRef, 'SYSTEM', `${Math.round(delay/1000)}秒后尝试重连 (第${reconnectAttempts}次)`)
  // 多次重连失败（典型场景：云端反向代理不放行 WebSocket 升级）时，
  // 切换到 HTTP 轮询，保证定位/姿态/实时指标仍然持续刷新，而不是页面停在“未连接”。
  if (API_CONFIG.ALLOW_HTTP_POLLING && reconnectAttempts >= 3) startPolling(vmRef)
  reconnectTimer = setTimeout(() => {
    if (!isManualClose && vmRef) connectWebSocket(vmRef)
  }, delay)
}

// ============================================================
// HTTP 轮询兜底（云端部署形态）
// 与 WebSocket 推送等价：汇总指标 / 姿态记录 / 定位轨迹，且不写数据流日志避免刷屏
// ============================================================
let pollTimer = null
let lastPostureTs = 0

function stopPolling() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}

function startPolling(vm) {
  if (pollTimer || !vm) return
  log(vm, 'SYSTEM', '实时推送不可用，已切换为 HTTP 轮询（5 秒/次）')
  pollOnce(vm)
  pollTimer = setInterval(() => pollOnce(vm), 5000)
}

async function pollOnce(vm) {
  if (!vm) return
  const base = API_CONFIG.BASE_URL
  try {
    const r = await fetch(`${base}/realtime/summary`).catch(() => null)
    if (r && r.ok) {
      const d = await r.json()
      if (d && d.success && Array.isArray(d.animals)) applySummary(vm, d)
      vm.isConnected = true
      if (!/轮询/.test(String(vm.connectionStatus))) vm.connectionStatus = '已连接 (HTTP 轮询)'
    }
    const p = await fetch(`${base}/posture/latest?limit=12`).catch(() => null)
    if (p && p.ok) applyPosture(vm, await p.json())
    const l = await fetch(`${base}/location/latest`).catch(() => null)
    if (l && l.ok) applyLocation(vm, await l.json())
    if (vm.updateLastUpdate) vm.updateLastUpdate()
  } catch (e) { /* 静默：等下一轮 */ }
}

function applySummary(vm, d) {
  const list = Array.isArray(vm.animals) ? vm.animals : (vm.animals = [])
  let changed = false
  d.animals.forEach(item => {
    let a = list.find(x => x.id === item.id)
    if (!a) {
      a = { ...item }
      list.push(a)
      changed = true
    }
    const keys = ['status', 'behavior', 'behaviorType', 'posture', 'postureType', 'healthScore',
      'latitude', 'longitude', 'deviceId', 'battery', 'speed']
    keys.forEach(k => { if (item[k] !== undefined) a[k] = item[k] })
    a.temperature = item.temperature != null ? Number(item.temperature).toFixed(1) : a.temperature
    a.heartRate = item.heartRate != null ? item.heartRate : a.heartRate
    a.steps = item.steps != null ? item.steps : a.steps
    changed = true
  })
  if (changed && vm.stats) {
    vm.stats.totalAnimals = list.length
    vm.stats.normal = list.filter(x => x.status === 'normal').length
    vm.stats.alert = list.filter(x => x.status === 'alert').length
    vm.stats.dataReceived = d.dataReceived != null ? d.dataReceived : vm.stats.dataReceived
    vm.dataCount = vm.stats.dataReceived
  }
}

function applyPosture(vm, payload) {
  const records = (payload && payload.records) || []
  if (!records.length) return
  const fresh = records.filter(r => (r.ts || 0) > lastPostureTs)
  if (!fresh.length) return
  lastPostureTs = Math.max(lastPostureTs, ...fresh.map(r => r.ts || 0))
  const mapped = fresh.map(r => ({
    time: r.time || new Date().toLocaleString('zh-CN'),
    animalId: r.animalId,
    posture: r.posture,
    confidence: r.confidence != null ? Math.round(r.confidence) : 0,
    duration: r.duration || 0,
    tiltAngle: r.tiltAngle != null ? r.tiltAngle : null
  }))
  vm.postureRecords = [...mapped, ...(vm.postureRecords || [])].slice(0, 50)
}

function applyLocation(vm, payload) {
  const positions = (payload && payload.positions) || []
  if (!positions.length) return
  const list = Array.isArray(vm.locationData) ? vm.locationData : (vm.locationData = [])
  positions.forEach(p => {
    const lat = p.lat != null ? p.lat : p.latitude
    const lng = p.lng != null ? p.lng : p.longitude
    let rec = list.find(l => l.id === p.id)
    if (!rec) {
      rec = { id: p.id }
      list.push(rec)
    }
    Object.assign(rec, {
      latitude: lat,
      longitude: lng,
      timestamp: p.timestamp || new Date().toLocaleString('zh-CN'),
      speed: p.speed != null ? p.speed : rec.speed,
      behavior: p.behavior || rec.behavior,
      heartRate: p.heartRate != null ? p.heartRate : rec.heartRate,
      temperature: p.temperature != null ? p.temperature : rec.temperature,
      battery: p.battery != null ? p.battery : rec.battery,
      status: p.status || rec.status
    })
  })
}

// ============================================================
// 消息分发
// ============================================================
function handleMessage(msg) {
  if (!vmRef) return
  const vm = vmRef

  switch (msg.type) {
    case 'connection_established':
      reconnectAttempts = 0  // 重置重连计数
      log(vm, 'SYSTEM', `连接确认: ${msg.message}，sessionId=${msg.sessionId}`)
      // 前端标记已连接
      if (!vm.isConnected) {
        vm.isConnected = true
        vm.connectionStatus = '已连接 (WebSocket)'
        vm.showNotification('success', '实时连接', 'WebSocket 已与后端建立连接')
      }
      break

    case 'pong':
      // 心跳响应，正常忽略
      break

    case 'subscribed':
      log(vm, 'SYSTEM', `订阅成功: animalId=${msg.animalId}`)
      break

    case 'realtime_data':
      handleRealtimeData(vm, msg)
      break

    case 'posture_update':
      handlePostureUpdate(vm, msg)
      break

    case 'behavior_update':
      handleBehaviorUpdate(vm, msg)
      break

    case 'location_update':
      handleLocationUpdate(vm, msg)
      break

    case 'health_alert':
      handleHealthAlert(vm, msg)
      break

    case 'error':
      log(vm, 'ERROR', `后端错误: ${msg.message}`)
      break

    default:
      log(vm, 'DEBUG', `收到未知消息类型: ${msg.type}`)
  }
}

// ============================================================
// 实时传感器数据 - 最重要
// ============================================================
function handleRealtimeData(vm, msg) {
  const animalId = msg.animalId
  const data = msg.data || {}

  // 1. 尝试找已有动物卡片
  let animal = vm.animals.find(a => a.id === animalId)

  if (!animal) {
    animal = {
      id: animalId,
      type: animalId.startsWith('cow') ? 'cow' : animalId.startsWith('sheep') ? 'sheep' : 'cow',
      status: 'unknown',
      temperature: null,
      heartRate: null,
      steps: null,
      behavior: null,
      posture: null,
      healthScore: null,
      latitude: null,
      longitude: null,
    }
    vm.animals.push(animal)
    log(vm, 'SYSTEM', `发现新动物: ${animalId}`)
  }

  // 2. 更新字段（字段名对齐前端 mock 格式）
  animal.temperature = data.temperature != null ? String(data.temperature.toFixed(1)) : animal.temperature
  if (data.heartRate != null) animal.heartRate = data.heartRate
  if (data.stepCount != null) animal.steps = data.stepCount
  // 后端实时帧同时携带行为/姿态/定位/健康分；WS 新建的卡片若缺失这些字段会显示“未知”，这里补齐
  if (data.behavior) { animal.behaviorType = data.behavior; animal.behavior = behaviorMap[data.behavior] || data.behavior }
  if (data.posture) { animal.postureType = data.posture; animal.posture = postureMap[data.posture] || data.posture }
  if (data.latitude != null) animal.latitude = data.latitude
  if (data.longitude != null) animal.longitude = data.longitude
  if (data.healthScore != null) animal.healthScore = data.healthScore
  if (data.battery != null) animal.battery = data.battery

  // 与后端实时摘要的体温、心率阈值保持一致。
  if (data.heartRate != null || data.temperature != null) {
    const pulse = animal.heartRate
    const temp = animal.temperature
    const abnormal = (pulse != null && (pulse > 90 || pulse < 40))
      || (temp != null && (temp > 39.5 || temp < 38))
    animal.status = abnormal ? 'alert' : 'normal'
  }

  // 4. 更新统计数据
  vm.dataCount = (vm.dataCount || 0) + 1
  if (vm.stats) vm.stats.dataReceived = vm.dataCount
  const alertCount = vm.animals.filter(a => a.status === 'alert').length
  const normalCount = vm.animals.filter(a => a.status === 'normal').length
  vm.stats.alert = alertCount
  vm.stats.normal = normalCount
  vm.stats.totalAnimals = vm.animals.length

  // 5. 追加实时日志
  vm.addLog('WS', `${animalId}: HR=${data.heartRate||'-'} Temp=${data.temperature||'-'}°C Steps=${data.stepCount||'-'}`)
  vm.updateLastUpdate()
}

// ============================================================
// 姿态更新
// ============================================================
function handlePostureUpdate(vm, msg) {
  const animalId = msg.animalId
  const posture = msg.posture || 'unknown'

  // 更新对应动物的行为字段（前端行为字段 = posture）
  const animal = vm.animals.find(a => a.id === animalId)
  if (animal) {
    animal.behavior = translatePosture(posture)
  }

  // 追加姿态记录（保留最近 50 条）
  const record = {
    time: new Date().toLocaleString('zh-CN'),
    animalId,
    posture: translatePosture(posture),
    confidence: msg.confidence != null ? Math.round(msg.confidence * 100) : 0,
    duration: msg.duration || 0,
    tiltAngle: msg.tiltAngle || null,
  }
  vm.postureRecords = [record, ...vm.postureRecords].slice(0, 50)

  vm.addLog('WS', `姿态: ${animalId} → ${record.posture} (${record.confidence}%)`)
}

// ============================================================
// 行为更新
// ============================================================
function handleBehaviorUpdate(vm, msg) {
  const animalId = msg.animalId
  const behavior = msg.behavior || 'unknown'

  // 更新对应动物的行为
  const animal = vm.animals.find(a => a.id === animalId)
  if (animal) {
    animal.behavior = translateBehavior(behavior)
  }

  // 追加行为记录
  const record = {
    time: new Date().toLocaleString('zh-CN'),
    animalId,
    behavior: translateBehavior(behavior),
    temperature: animal ? animal.temperature : null,
    heartRate: animal ? animal.heartRate : null,
    status: '正常',
  }
  vm.animalRecords = [record, ...vm.animalRecords].slice(0, 50)

  vm.addLog('WS', `行为: ${animalId} → ${record.behavior}`)
}

// ============================================================
// 位置更新
// ============================================================
function handleLocationUpdate(vm, msg) {
  const animalId = msg.animalId
  // 兼容后端字段名 latitude/lngitude（也接受前端习惯 lat/lng）
  const lat = msg.lat ?? msg.latitude
  const lng = msg.lng ?? msg.longitude

  // 追加或更新位置轨迹
  let locRecord = vm.locationData.find(l => l.id === animalId)
  if (!locRecord) {
    locRecord = { id: animalId, latitude: lat, longitude: lng, timestamp: new Date().toLocaleString('zh-CN') }
    vm.locationData.push(locRecord)
  } else {
    locRecord.latitude = lat
    locRecord.longitude = lng
    locRecord.timestamp = new Date().toLocaleString('zh-CN')
  }
  // 定位页同时展示行为/速度/生命体征，后端帧里带了就一并更新，避免列表出现“未知 / -- m/s”
  if (msg.speed != null) locRecord.speed = msg.speed
  if (msg.behavior) locRecord.behavior = msg.behavior
  if (msg.status) locRecord.status = msg.status
  if (msg.heartRate != null) locRecord.heartRate = msg.heartRate
  if (msg.temperature != null) locRecord.temperature = msg.temperature
  if (msg.battery != null) locRecord.battery = msg.battery

  vm.addLog('WS', `位置: ${animalId} (${lat?.toFixed(4)}, ${lng?.toFixed(4)})`)
}

// ============================================================
// 健康预警（后端 MlCallbackController 推送）
// ============================================================
function handleHealthAlert(vm, msg) {
  const animalId = msg.animalId
  const level = msg.alertLevel || msg.level || 'WARNING'
  const message = msg.message || msg.alertMessage || '健康异常'

  // 更新动物卡片状态
  const animal = vm.animals.find(a => a.id === animalId)
  if (animal) {
    animal.status = 'alert'
    if (msg.alertType) animal.alertType = msg.alertType
  }

  // 追加预警记录（保留最近 50 条）
  if (Array.isArray(vm.alertRecords)) {
    vm.alertRecords = [{
      time: new Date().toLocaleString('zh-CN'),
      animalId,
      level,
      type: msg.alertType || 'HEALTH',
      message,
    }, ...vm.alertRecords].slice(0, 50)
  }

  // 弹窗提醒（仅 WARNING / CRITICAL）
  if (vm.showNotification && (level === 'CRITICAL' || level === 'WARNING')) {
    vm.showNotification(level === 'CRITICAL' ? 'error' : 'warning', '健康预警', `${animalId}: ${message}`)
  }

  const alertCount = vm.animals.filter(a => a.status === 'alert').length
  if (vm.stats) vm.stats.alert = alertCount

  log(vm, 'WS', `健康预警 ${animalId} [${level}]: ${message}`)
}

// ============================================================
// 字段翻译：后端 → 前端展示
// ============================================================
const postureMap = {
  standing: '站立',
  lying: '躺卧',
  walking: '行走',
  feeding: '采食',
  running: '奔跑',
  resting: '休息',
  unknown: '未知',
  abnormal: '异常',
}

const behaviorMap = {
  resting: '休息',
  standing: '站立',
  walking: '行走',
  feeding: '采食',
  running: '奔跑',
  unknown: '未知',
}

function translatePosture(p) {
  return postureMap[p] || p || '未知'
}

function translateBehavior(b) {
  return behaviorMap[b] || b || '未知'
}

// ============================================================
// 辅助：写入日志
// ============================================================
function log(vm, source, message) {
  if (vm && vm.addLog) {
    vm.addLog(source, message)
  } else {
    console.log(`[${source}] ${message}`)
  }
}

// ========================================
// 云牧智感 - API 配置
// ========================================
// 两种运行形态：
//   1) 本地开发/演示：前端由 Vite 起在 localhost，Java 在 :8080、Python 在 :5000
//   2) 云端单端口部署：静态页与后端由同一个服务提供，接口一律走同源 /api
// 判定依据是 hostname：本地回环 -> 直连本机端口；其它域名 -> 同源相对路径。
const LOCAL_HOSTS = ['localhost', '127.0.0.1', '0.0.0.0', '::1']
// 只有「本地回环 + 开发服务器端口」才直连 Java(8080)/Python(5000)。
// 回环地址上的其它端口（例如本地预览云端产物）仍按同源处理，避免误连本机后端。
const DEV_PORTS = ['3000', '5173', '4173', '5500', '8081', '']
const host = typeof location !== 'undefined' ? location.hostname : ''
const port = typeof location !== 'undefined' ? (location.port || '') : ''
const isLocal = LOCAL_HOSTS.includes(host) && DEV_PORTS.includes(port)

// 允许用构建期变量强制指定（如 VITE_API_BASE=https://api.example.com）
const ENV_BASE = import.meta.env?.VITE_API_BASE || ''

export const API_CONFIG = {
  BASE_URL: ENV_BASE ? `${ENV_BASE}/api` : (isLocal ? 'http://localhost:8080/api' : '/api'),
  ML_SERVICE_URL: ENV_BASE ? `${ENV_BASE}/api` : (isLocal ? 'http://localhost:5000/api' : '/api'),
  // WebSocket 地址：本地直连 Java 的 8080，云端走同源 /ws 由反向代理升级
  WS_URL: ENV_BASE
    ? `${ENV_BASE.replace(/^http/, 'ws')}/ws/animal-data`
    : (isLocal
      ? `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.hostname}:8080/ws/animal-data`
      : `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws/animal-data`),
  // 云端部署形态下 WS 可能被反向代理拦截，此时自动降级为 HTTP 轮询
  ALLOW_HTTP_POLLING: !isLocal,
  // WebSocket 鉴权令牌：与后端 yunmu.websocket.auth-token 一致。
  // 留空表示后端未开启 WS 鉴权（本地演示默认）
  WS_TOKEN: import.meta.env?.VITE_WS_TOKEN || ''
}

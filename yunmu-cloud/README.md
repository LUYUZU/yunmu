# 云牧智感 · 云端演示版（单端口）

把「高原牛羊行为 AI 监测系统」打包成**一个 HTTP 服务**，供评审/组长在任意网络下直接打开链接查看，
不依赖本地电脑常开，也不需要数据库、Redis 或 MQTT Broker。

## 与本地三件套的关系

| 形态 | 链路 |
|------|------|
| 本地完整版 | Vue(3000) → Java Spring Boot(8080) → Python ML(5000) → SQL Server / Redis / MQTT |
| 云端演示版 | 本服务一个进程：静态页 + `/api/**` + `/ws/animal-data` |

接口契约与 Java 后端保持一致（`/api/animals`、`/api/realtime/summary`、`/api/steps/*`、
`/api/behavior/statistics/*`、`/api/devices/*`、`/api/llm/*`），因此**同一份前端产物**在两种形态下都能跑：
前端按 hostname 自动判定走 `localhost:8080` 还是同源 `/api`。

## 数据来源

- 12 只个体（8 牛 + 4 羊）的状态机：作息驱动的行为切换（采食/行走/站立/休息/奔跑）、步数累计、
  北斗坐标游走、体温/心率噪声、电量与信号衰减；
- 预置 8 天逐小时历史，保证「步数趋势 / 行为统计 / 历史数据」首屏即有 7 天曲线；
- 3 例可解释异常（2 例体况、1 例活动量），对应预警面板与健康评分；
- 14 个项圈中 12 个在线、1 个延迟、1 个离线，另有 3 个空闲项圈用于演示绑定/换绑。

> 这是**演示数据引擎**，不是生产后端。算法参数取自 `yunmu-python` 的规则引擎
> （行为-姿态映射、步频、体温/心率阈值、IQR 活动量判定思路）。

## 本地运行

```bash
cd yunmu-cloud
pip install -r requirements.txt
PORT=8000 python server.py
# 打开 http://localhost:8000
```

Windows PowerShell：

```powershell
$env:PORT=8000; python server.py
```

## 环境变量

| 变量 | 说明 |
|------|------|
| `PORT` | 监听端口，默认 8000（云端由平台注入） |
| `DEEPSEEK_API_KEY` | 可选。配置后 AI 助手走 DeepSeek；未配置时使用**本地分析引擎**（基于实时畜群指标生成回答，功能完整可演示） |
| `DEEPSEEK_MODEL` | 可选，默认 `deepseek-chat` |

## 前端产物从哪来

```bash
cd ../yunmu-web-vue
npm run build -- --outDir dist-cloud
# 把 dist-cloud 的内容拷进 yunmu-cloud/web/
```

前端为云端做的兼容（均可回退，不影响本地开发）：

1. `utils/config.js`：本地开发端口直连 8080/5000，其它域名一律同源 `/api`；WS 同理。
2. `utils/websocket.js`：连续 3 次连接失败自动降级为 **HTTP 轮询**（`/realtime/summary`、
   `/posture/latest`、`/location/latest`），反向代理不放行 WS 时页面依然实时刷新。
3. 深链接：`/#overview`、`/#steps`、`/#posture` 等可直接定位到指定模块。

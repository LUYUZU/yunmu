# 云牧智感本地前端

## 本地启动

本地开发环境的用户端和管理端统一使用账号 `admin` 和密码 `admin123`。登录时选择相应的入口。切换入口前，请先退出当前账号。

先重启本地 Java 后端，使用 JDK 21 和项目默认的 `dev` 配置。数据库和其他服务的配置见 [RUN_GUIDE.md](../RUN_GUIDE.md)。

```powershell
Set-Location yunmu-backend
mvn spring-boot:run
```

在另一个终端运行前端。

```powershell
Set-Location yunmu-web-vue
npm install
npm run dev
```

| 入口 | 账号 | 首页 |
| --- | --- | --- |
| [用户端登录](http://localhost:3000/login) | `admin` | `/pasture` |
| [管理端登录](http://localhost:3000/admin/login) | `admin` | `/admin` |

Java 启动时会给新建或原来没有密码的本地 `admin` 账号写入 BCrypt 密码散列。已有密码会保留。若预先设置了 `YUNMU_ADMIN_PASSWORD`，则优先用它初始化。

登录用户端会获得 `USER` 会话，登录管理端会获得 `ADMIN` 会话。共用密码仅适合本地演示，任何知道密码的人都可以从管理端登录。正式部署请使用独立数据库和 `prod` 配置，分别设置 `YUNMU_ADMIN_PASSWORD` 与 `YUNMU_KEEPER_PASSWORD` 初始化管理和饲养员账号。

## 构建与查看

- `npm run build` 生成 `dist`。
- 自行部署本地完整版前端时，请让静态服务把 `/login`、`/pasture/*` 和 `/admin/*` 回退到 `index.html`，保留 API 和 WebSocket 的代理配置。
- 对外部署 Java 服务前请配置独立的 `YUNMU_JWT_SECRET`，至少 32 个字节，并使用 HTTPS。
- 地图在进入北斗定位页后加载，依赖高德地图服务。AI 助手沿用 Java 和 Python 的服务链路。
- `yunmu-cloud` 为独立的既有云端演示版，本次不替换它的静态网页或后端。

## 代码入口

- `src/views/Login.vue` 是两个登录入口共用的表单。
- `src/router/workspaces.js` 定义用户端和管理端的路由、导航和角色。
- `src/views/PastureHome.vue` 是牧场概览，`src/components/tabs/OverviewTab.vue` 是管理端运行总览。
- `src/components/tabs/` 存放动物监测、定位、姿态、步数、历史数据、报告、设备和 AI 助手。

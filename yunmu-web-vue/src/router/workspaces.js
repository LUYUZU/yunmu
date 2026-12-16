const item = (id, name, icon, description = '') => ({ id, name, icon, description })

const monitor = [
  item('animals', '动物监测', 'paw', '按个体查看最新行为、体温和心率记录。'),
  item('location', '北斗定位', 'location-dot', '在地图上查看上报位置和移动轨迹。'),
  item('posture', '姿态识别', 'person-walking', '查看项圈识别出的活动和姿态。'),
  item('steps', '步数统计', 'shoe-prints', '按个体查看步数和活动分布。')
]
const insights = [
  item('analysis', '分析报告', 'chart-column', '查看行为统计和健康概况。'),
  item('ai', 'AI 助手', 'wand-magic-sparkles', '围绕畜群行为和健康数据提问。')
]

export const workspaces = {
  USER: {
    root: '/pasture', login: '/login', label: '用户端', title: '牧场工作台', initials: '牧',
    groups: [{ label: '日常巡查', items: [item('overview', '牧场概览', 'house'), ...monitor, ...insights] }]
  },
  ADMIN: {
    root: '/admin', login: '/admin/login', label: '管理端', title: '运维控制台', initials: '管',
    groups: [
      { label: '系统运行', items: [
        item('overview', '运行总览', 'gauge-high'),
        item('devices', '项圈设备', 'satellite-dish', '查看设备在线情况，管理项圈与动物的绑定。'),
        item('data', '数据管理', 'database', '查询个体历史记录并导出结果。')
      ] },
      { label: '畜群监测', items: monitor },
      { label: '分析工具', items: insights }
    ]
  }
}

export const workspacePages = role => workspaces[role].groups.flatMap(group => group.items)
export const workspacePath = (role, page) => workspaces[role].root + (page === 'overview' ? '' : '/' + page)

export function landingPath(role, requested) {
  return workspacePages(role).map(p => workspacePath(role, p.id)).includes(requested)
    ? requested
    : workspaces[role].root
}

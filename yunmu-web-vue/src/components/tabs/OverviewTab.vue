<template>
  <div class="admin-home">
    <div class="ops-heading">
      <div><h1>运行总览</h1><p>最近更新 {{ updated }} · {{ connected ? '监测服务已连接' : '等待监测服务连接' }}</p></div>
      <button class="work-action" :disabled="busy || fetching" @click="reload">
        <i class="fas fa-rotate" :class="{ 'fa-spin': busy || fetching }"></i> 刷新总览
      </button>
    </div>
    <div class="ops-kpis">
      <router-link v-for="metric in metrics" :key="metric.label" :to="'/admin/' + metric.target">
        <span><i class="fas" :class="'fa-' + metric.icon"></i>{{ metric.label }}</span>
        <strong>{{ metric.value }}</strong>
        <small>{{ metric.note }}<i class="fas fa-arrow-right"></i></small>
      </router-link>
    </div>
    <div class="ops-panels">
      <section class="ops-panel">
        <div class="ops-title"><h2>项圈上报状态</h2><router-link to="/admin/devices" class="work-text">管理设备 <i class="fas fa-arrow-right"></i></router-link></div>
        <div v-if="devices" class="ops-devices">
          <div class="ops-ring" :style="ring"><div><strong>{{ devices.length ? onlinePct + '%' : '—' }}</strong>在线率</div></div>
          <dl><div v-for="item in states" :key="item.name">
            <dt><span :style="{ background: item.color }"></span>{{ item.name }}</dt><dd>{{ item.count }} 台</dd>
          </div></dl>
        </div>
        <p v-else class="work-empty">{{ fetching ? '正在获取设备状态…' : '设备状态获取失败，请刷新总览。' }}</p>
        <p class="ops-note">5 分钟内有上报为在线，超过 30 分钟或无记录为离线。</p>
      </section>
      <section class="ops-panel">
        <div class="ops-title"><h2>数据模拟器</h2><span class="work-tag" :class="{ normal: running }">{{ running ? '运行中' : '已停止' }}</span></div>
        <p class="ops-description">模拟器按设备协议上报数据，生成的记录会写入数据库。停止后，已写入的记录会保留。</p>
        <div class="ops-sim">
          <span>模拟项圈 <b>{{ info.devices ? info.devices.length : 0 }}</b></span>
          <span>上报间隔 <b>{{ info.intervalMs ? info.intervalMs / 1000 + ' 秒' : '—' }}</b></span>
        </div>
        <button :disabled="busy || !connected" class="work-action" :class="{ 'stop-sim': running }" @click="$emit('toggle-simulator')">
          <i class="fas" :class="running ? 'fa-stop' : 'fa-play'"></i> {{ running ? '停止模拟器' : '启动模拟器' }}
        </button>
      </section>
    </div>
    <section class="ops-panel">
      <div class="ops-title">
        <h2>运行日志 <small>当前会话</small></h2>
        <div class="ops-buttons">
          <label><input type="checkbox" v-model="follow" /> 跟随最新</label>
          <select aria-label="日志来源" v-model="source"><option value="">全部来源</option><option v-for="name in sources" :key="name">{{ name }}</option></select>
          <button class="work-text" @click="hidden = !hidden">{{ hidden ? '恢复显示' : '清空视图' }}</button>
        </div>
      </div>
      <div class="ops-logs" ref="logs">
        <div v-for="log in filtered" :key="log.id" class="ops-log">
          <time :title="log.time">{{ log.time.split(' ').pop() }}</time><span :class="{ 'ops-error': log.source === 'ERROR' }">{{ log.source }}</span><p>{{ log.message }}</p>
        </div>
        <p v-if="!filtered.length" class="work-empty">当前没有可显示的日志</p>
      </div>
    </section>
  </div>
</template>
<script>
import { API_CONFIG } from '../../utils/config.js'

export default {
  name: 'AdminOverview',
  props: { stats: Object, logs: Array, busy: Boolean, updated: String, connected: Boolean, running: Boolean, info: Object },
  data: () => ({ devices: null, fetching: false, source: '', hidden: false, follow: true, checkedAt: 0 }),
  computed: {
    states() {
      const groups = [
        { name: '在线', count: 0, color: '#198575' },
        { name: '延迟', count: 0, color: '#e6a44c' },
        { name: '离线', count: 0, color: '#cedae3' }
      ]
      for (const d of this.devices || []) {
        const minutes = (this.checkedAt - Date.parse(d.lastReportTime)) / 60000
        groups[minutes < 5 ? 0 : minutes < 30 ? 1 : 2].count++
      }
      return groups
    },
    onlinePct() { return Math.round(this.states[0].count / (this.devices?.length || 1) * 100) },
    ring() {
      const [online, delayed, offline] = this.states
      const size = this.devices?.length || 1
      const a = online.count / size * 100
      const b = a + delayed.count / size * 100
      return { background: 'conic-gradient(' + online.color + ' 0 ' + a + '%, ' + delayed.color + ' ' + a + '% ' + b + '%, ' + offline.color + ' ' + b + '% 100%)' }
    },
    metrics() {
      const free = this.devices?.filter(d => !d.boundAnimalId).length
      return [
        { label: '项圈总数', icon: 'satellite-dish', value: this.devices?.length ?? '—', note: this.devices ? free + ' 台待绑定' : '状态待更新', target: 'devices' },
        { label: '监测动物', icon: 'cow', value: this.stats.totalAnimals, note: this.stats.normal + ' 只状态正常', target: 'animals' },
        { label: '异常提醒', icon: 'triangle-exclamation', value: this.stats.alert, note: '查看监测记录', target: 'animals' },
        { label: '累计接收', icon: 'database', value: this.stats.dataReceived.toLocaleString('zh-CN'), note: '查询历史数据', target: 'data' }
      ]
    },
    sources() { return Array.from(new Set(this.logs.map(log => log.source))) },
    filtered() { return this.hidden ? [] : this.logs.filter(log => !this.source || this.source === log.source) }
  },
  watch: {
    filtered() { if (this.follow) this.$nextTick(() => { if (this.$refs.logs) this.$refs.logs.scrollTop = 0 }) }
  },
  mounted() {
    this.loadDevices()
    this.deviceTimer = setInterval(this.loadDevices, 60000)
  },
  beforeDestroy() { clearInterval(this.deviceTimer) },
  methods: {
    reload() { this.loadDevices(); this.$emit('refresh') },
    async loadDevices() {
      if (this.fetching) return
      this.fetching = true
      try {
        const response = await fetch(API_CONFIG.BASE_URL + '/devices')
        const devices = response.ok ? await response.json() : null
        this.devices = Array.isArray(devices) ? devices : null
        this.checkedAt = Date.now()
      } catch { this.devices = null }
      finally { this.fetching = false }
    }
  }
}
</script>

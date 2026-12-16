<template>
  <WorkspaceShell :connected="isConnected" @refresh="refreshOverview" @logout="logout">
    <template v-if="currentTab === 'overview'">
      <OverviewTab v-if="isAdmin" :stats="stats" :logs="dataStreamLogs" :busy="loading.overview"
        :running="simulatorRunning" :info="simulatorInfo" :updated="lastUpdate" :connected="isConnected"
        @refresh="refreshOverview" @toggle-simulator="toggleSimulator" />
      <PastureHome v-else :animals="animals" :busy="loading.overview" :updated="lastUpdate" :connected="isConnected"
        @refresh="refreshOverview" @inspect="inspectAnimal" />
    </template>
    <AnimalsTab v-if="currentTab==='animals'"
      :animals="animals" :animalFilter="animalFilter" :animalRecords="animalRecords" :loading="loading.animals"
      @load="loadAnimalData" @export="exportAnimalData" @notify="showNotification" @update="updateLastUpdate" />
    <LocationTab v-if="currentTab==='location'"
      :locationData="locationData" :locationUpdateInterval="locationUpdateInterval" :loading="loading.location"
      @load="loadLocationData" @clear="clearLocationTrace" @interval-change="onIntervalChange"
      @notify="showNotification" @update="updateLastUpdate" />
    <PostureTab v-if="currentTab==='posture'"
      :animals="animals" :postureFilter="postureFilter" :postureRecords="postureRecords" :loading="loading.posture"
      @load="loadPostureData" @analyze="analyzePosture" @notify="showNotification" @update="updateLastUpdate" />
    <StepsTab v-if="currentTab==='steps'"
      :stepStats="stepStats" :stepHourlyData="stepHourlyData" :loading="loading.steps"
      :devices="devicesForAnalysis" :simulatorRunning="simulatorRunning"
      @load="loadStepData" @refresh="refreshStepStats" @device-change="onStepsDeviceChange"
      @notify="showNotification" @update="updateLastUpdate" />
    <DataTab v-if="currentTab==='data'"
      :historyData="historyData" :dataFilter="dataFilter" :loading="loading.data"
      @filter="filterData" @export-all="exportAllData" @export-filtered="exportFilteredData"
      @notify="showNotification" @update="updateLastUpdate" />
    <AnalysisTab v-if="currentTab==='analysis'"
      :stats="stats" :analysis="analysis" :healthReport="healthReport" :loading="loading.analysis" :simulatorRunning="simulatorRunning"
      :devices="devicesForAnalysis"
      @load="loadBehaviorStatistics" @generate="generateHealthReport"
      @notify="showNotification" @update="updateLastUpdate" />
    <DeviceTab v-if="currentTab==='devices'" @notify="showNotification" />
    <AiAssistantTab v-if="currentTab==='ai'" />
    <div role="status" class="notification" v-if="notification.show" :class="[notification.type, {show: notification.show}]">
      <i :class="notificationIcon"></i>
      <div class="notification-content">
        <div>{{ notification.title }}</div>
        <div>{{ notification.message }}</div>
      </div>
      <button class="notification-close" aria-label="关闭通知" @click="closeNotification"><i class="fas fa-times"></i></button>
    </div>
  </WorkspaceShell>
</template>

<script>
import WorkspaceShell from './components/WorkspaceShell.vue'
import PastureHome from './views/PastureHome.vue'
import { workspaces } from './router/workspaces.js'
import OverviewTab from './components/tabs/OverviewTab.vue'
import AnimalsTab from './components/tabs/AnimalsTab.vue'
import LocationTab from './components/tabs/LocationTab.vue'
import PostureTab from './components/tabs/PostureTab.vue'
import StepsTab from './components/tabs/StepsTab.vue'
import DataTab from './components/tabs/DataTab.vue'
import AnalysisTab from './components/tabs/AnalysisTab.vue'
import DeviceTab from './components/tabs/DeviceTab.vue'
import AiAssistantTab from './components/tabs/AiAssistantTab.vue'
import { checkBackendStatus, loadOverviewFromBackend, loadAnimalData, loadBehaviorStatistics, loadStepDataFromBackend, loadHistoryDataFromBackend, fetchSimulatorStatus, startSimulator, stopSimulator } from './utils/api.js'
import { formatTime, convertToCSV, downloadFile } from './utils/utils.js'
import { API_CONFIG } from './utils/config.js'
import { connectWebSocket, disconnectWebSocket } from './utils/websocket.js'

export default {
  name: 'App',
  components: { WorkspaceShell, PastureHome, OverviewTab, AnimalsTab, LocationTab, PostureTab, StepsTab, DataTab, AnalysisTab, DeviceTab, AiAssistantTab },
  data() {
    return {
      isConnected: false,
      simulatorRunning: false,
      simulatorInfo: { intervalMs: 0, anomalyRate: 0, devices: [] },
      connectionStatus: '\u672a\u8fde\u63a5',
      dataCount: 0,
      lastUpdate: '--:--:--',
      loading: { overview: false, animals: false, location: false, posture: false, steps: false, data: false, analysis: false },
      stats: { totalAnimals: 0, normal: 0, alert: 0, dataReceived: 0 },
      animals: [],
      dataStreamLogs: [],
      animalFilter: { animalId: '' },
      animalRecords: [],
      locationUpdateInterval: 5000,
      simulatorTimer: null,
      locationTimer: null,
      locationData: [],
      postureFilter: { animalId: '' },
      postureRecords: [],
      stepStats: { todaySteps: 0, walkingDistance: 0, activeTime: 0, stepFrequency: 0 },
      stepHourlyData: [],
      dataFilter: { startDate: '', endDate: '', dataType: '' },
      historyData: [],
      analysis: { healthAlerts: 0, postureAlerts: 0, stepAlerts: 0, locationAlerts: 0 },
      healthReport: { totalAnimals: 0, normalAnimals: 0, alertAnimals: 0 },
      notification: { show: false, type: 'info', title: '', message: '' },
    }
  },
  watch: {
    currentTab(tab) {
      if (this.locationTimer) clearInterval(this.locationTimer)
      if (tab === 'overview') this.refreshOverview()
      else this.autoLoadTab(tab)
    }
  },
  computed: {
    currentTab() { return this.$route.meta.page?.id },
    notificationIcon() {
      const m = { success: 'fas fa-check-circle', error: 'fas fa-exclamation-circle', warning: 'fas fa-exclamation-triangle', info: 'fas fa-info-circle' }
      return m[this.notification.type] || m.info
    },
    devicesForAnalysis() {
      return this.animals.map(a => ({
        deviceId: a.id,
        animalType: a.type || a.animalType || ''
      }))
    },
    isAdmin() { return this.$route.meta.role === 'ADMIN' }
  },
  methods: {
    inspectAnimal(id) {
      this.animalFilter.animalId = id
      this.$router.push('/pasture/animals')
    },
    autoLoadTab(tab) {
      if (tab === 'animals') this.loadAnimalData({ silent: true })
      else if (tab === 'data') this.filterData({ silent: true })
      else if (tab === 'posture') this.loadPostureData({ silent: true })
      else if (tab === 'location') this.loadLocationData({ silent: true })
      else if (tab === 'analysis') this.loadBehaviorStatistics({ silent: true })
    },
    async refreshOverview() {
      await checkBackendStatus(this)
      if (!this.isConnected) return
      this.loading.overview = true
      try {
        await loadOverviewFromBackend(this)
        if (this.isAdmin) await this.refreshSimulatorStatus()
        this.updateLastUpdate()
      } finally { this.loading.overview = false }
    },
    async toggleSimulator() {
      if (this.simulatorRunning) await this.doStopSimulator()
      else await this.doStartSimulator()
    },
    async doStartSimulator() {
      this.loading.overview = true
      this.addLog('SYSTEM', '正在启动数据模拟器…')
      const res = await startSimulator(this)
      this.loading.overview = false
      const d = res && res.data
      if (!res || !res.ok || !d || !d.running) {
        const msg = (d && d.message) || '无法连接后端模拟器接口，请确认后端服务已启动'
        this.addLog('ERROR', '数据模拟器启动失败：' + msg)
        this.showNotification('error', '启动失败', msg)
        return
      }
      this.simulatorRunning = true
      this.simulatorInfo = d
      const devices = d.devices || []
      const unbound = devices.filter(x => !x.bound).map(x => String(x.code))
      this.addLog('SYSTEM', `数据模拟器已启动：${devices.length} 个项圈，每 ${Math.round((d.intervalMs || 5000) / 1000)} 秒上报一次`)
      if (unbound.length) {
        this.addLog('ERROR', `项圈 ${unbound.join('、')} 未绑定动物，其数据会被链路丢弃，请先在「项圈设备」页完成绑定`)
      }
      this.showNotification('success', '数据模拟器已启动',
        unbound.length ? `注意：项圈 ${unbound.join('、')} 未绑定动物` : '数据将走完整链路：Java → Python 推理 → 入库 → 实时推送')
      this.updateLastUpdate()
    },
    async doStopSimulator() {
      const res = await stopSimulator(this)
      if (!res?.ok || res.data?.running) {
        this.showNotification('error', '停止失败', res?.data?.message || '请检查模拟器状态')
        return
      }
      this.simulatorRunning = false
      this.simulatorInfo = { intervalMs: 0, anomalyRate: 0, devices: [] }
      this.addLog('SIM', '数据模拟器已停止')
      this.showNotification('info', '模拟器已停止',
        (res && res.data && res.data.message) || '已入库的数据保留在数据库中')
      this.refreshOverview()
    },
    async refreshSimulatorStatus() {
      const d = await fetchSimulatorStatus(this)
      if (d) {
        this.simulatorRunning = !!d.running
        this.simulatorInfo = d
      }
    },
    async loadAnimalData(opts) { await loadAnimalData(this, opts) },
    exportAnimalData() {
      if (!this.animalRecords.length) { this.showNotification('warning', '\u65e0\u6570\u636e', '\u6ca1\u6709\u53ef\u5bfc\u51fa\u7684\u6570\u636e'); return }
      downloadFile(convertToCSV(this.animalRecords), 'animal_data.csv', 'text/csv')
      this.showNotification('success', '\u5bfc\u51fa\u6210\u529f', '\u52a8\u7269\u76d1\u6d4b\u6570\u636e\u5df2\u5bfc\u51fa')
    },
    async loadLocationData(opts = {}) {
      this.loading.location = true
      try {
        const response = await fetch(API_CONFIG.BASE_URL + '/realtime/summary').catch(() => null)
        const summary = response?.ok ? await response.json() : null
        if (summary?.success && Array.isArray(summary.animals)) {
          this.locationData = summary.animals.filter(a => a.longitude != null && a.latitude != null)
        }
        if (opts.silent) return
        if (!this.locationData.length) this.showNotification('info', '\u65e0\u4f4d\u7f6e\u6570\u636e', '请等待项圈数据上报后重试')
        else this.showNotification('success', '\u52a0\u8f7d\u6210\u529f', `\u5df2\u52a0\u8f7d${this.locationData.length}\u6761\u4f4d\u7f6e\u6570\u636e`)
        this.updateLastUpdate()
      } finally { this.loading.location = false }
    },
    clearLocationTrace() { this.locationData = []; this.showNotification('info', '\u6e05\u9664\u6210\u529f', '\u4f4d\u7f6e\u8f68\u8ff9\u5df2\u6e05\u9664') },
    onIntervalChange(value) {
      if (typeof value === 'number' && value > 0) this.locationUpdateInterval = value
      if (this.locationTimer) clearInterval(this.locationTimer)
      this.locationTimer = setInterval(() => this.loadLocationData({ silent: true }), this.locationUpdateInterval)
      this.showNotification('info', '\u8bbe\u7f6e\u6210\u529f', `\u66f4\u65b0\u9891\u7387\u5df2\u8bbe\u7f6e\u4e3a ${this.locationUpdateInterval/1000} \u79d2`)
    },
    async loadPostureData(opts = {}) {
      this.loading.posture = true
      try {
        // 姿态记录平时由 WebSocket 推送；这里额外向后端要一次近 30 条，
        // 便于「加载数据」按钮与深链接直达时有内容（后端未提供该接口时保持原行为）。
        const r = await fetch(`${API_CONFIG.BASE_URL}/posture/latest?limit=30`).catch(() => null)
        if (r && r.ok) {
          const d = await r.json()
          if (d && d.success && Array.isArray(d.records) && d.records.length) {
            this.postureRecords = d.records.map(rec => ({
              time: rec.time,
              animalId: rec.animalId,
              posture: rec.posture,
              confidence: rec.confidence != null ? Math.round(rec.confidence) : 0,
              duration: rec.duration || 0,
              tiltAngle: rec.tiltAngle != null ? rec.tiltAngle : null
            }))
          }
        }
        if (opts.silent) return
        if (!this.postureRecords.length) this.showNotification('info', '\u65e0\u59ff\u6001\u6570\u636e', '请等待项圈数据上报后重试')
        else this.showNotification('success', '\u52a0\u8f7d\u6210\u529f', `\u5df2\u52a0\u8f7d ${this.postureRecords.length} \u6761\u59ff\u6001\u8bb0\u5f55`)
        this.updateLastUpdate()
      } finally { this.loading.posture = false }
    },
    analyzePosture() { this.showNotification('success', '\u5206\u6790\u5b8c\u6210', '\u59ff\u6001\u6570\u636e\u5206\u6790\u5b8c\u6210') },
    async loadStepData() {
      await loadStepDataFromBackend(this)
    },
    async onStepsDeviceChange(deviceId, range) {
      await loadStepDataFromBackend(this, deviceId, range, { silent: true })
    },
    refreshStepStats() {
      if (this.animals.length > 0) this.loadStepData()
      else this.showNotification('warning', '\u65e0\u52a8\u7269\u6570\u636e', '\u8bf7\u5148\u52a0\u8f7d\u6982\u89c8\u6570\u636e')
    },
    async filterData(opts) {
      await loadHistoryDataFromBackend(this, opts)
    },
    exportAllData() {
      if (!this.historyData.length) { this.showNotification('warning', '\u65e0\u6570\u636e', '\u6ca1\u6709\u53ef\u5bfc\u51fa\u7684\u6570\u636e'); return }
      downloadFile(convertToCSV(this.historyData), 'all_data.csv', 'text/csv')
      this.showNotification('success', '\u5bfc\u51fa\u6210\u529f', '\u5168\u90e8\u6570\u636e\u5df2\u5bfc\u51fa')
    },
    exportFilteredData() {
      if (!this.historyData.length) { this.showNotification('warning', '\u65e0\u6570\u636e', '\u6ca1\u6709\u53ef\u5bfc\u51fa\u7684\u6570\u636e'); return }
      downloadFile(convertToCSV(this.historyData), 'filtered_data.csv', 'text/csv')
      this.showNotification('success', '\u5bfc\u51fa\u6210\u529f', '\u7b5b\u9009\u7ed3\u679c\u5df2\u5bfc\u51fa')
    },
    async loadBehaviorStatistics(opts) { await loadBehaviorStatistics(this, opts) },
    generateHealthReport() {
      if (!this.healthReport.totalAnimals) { this.showNotification('warning', '\u65e0\u6570\u636e', '请等待项圈数据上报后重试'); return }
      this.showNotification('success', '\u751f\u6210\u6210\u529f', '\u5065\u5eb7\u62a5\u544a\u5df2\u751f\u6210')
      this.addLog('REPORT', '\u5065\u5eb7\u62a5\u544a\u751f\u6210\u5b8c\u6210')
    },
    addLog(source, message) { this.dataStreamLogs.unshift({ id: Date.now()+Math.random(), time: formatTime(new Date()), source, message }); if (this.dataStreamLogs.length > 100) this.dataStreamLogs = this.dataStreamLogs.slice(0, 100) },
    updateLastUpdate() { this.lastUpdate = formatTime(new Date()) },
    showNotification(type, title, message) {
      clearTimeout(this.notificationTimer)
      this.notification = { show: true, type, title, message }
      this.notificationTimer = setTimeout(this.closeNotification, 3000)
    },
    closeNotification() { this.notification.show = false },
    logout() {
      const login = workspaces[this.$route.meta.role].login
      this.$store.dispatch('auth/logout')
      this.$router.replace(login)
    }
  },
  mounted() {
    this.refreshOverview()
    connectWebSocket(this)
    if (this.isAdmin) {
      this.simulatorTimer = setInterval(() => this.refreshSimulatorStatus(), 8000)
    }
    if (this.currentTab !== 'overview') this.autoLoadTab(this.currentTab)
  },
  beforeDestroy() {
    clearTimeout(this.notificationTimer)
    if (this.locationTimer) clearInterval(this.locationTimer)
    if (this.simulatorTimer) clearInterval(this.simulatorTimer)
    disconnectWebSocket()
  }
}
</script>

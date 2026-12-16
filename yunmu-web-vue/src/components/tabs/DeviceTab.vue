<template>
  <div class="tab-content device-page">
    <div class="content-header">
      <h2><i class="fas fa-satellite-dish"></i> 项圈设备</h2>
      <div class="header-actions">
        <button class="btn btn-primary" :class="{ loading: loading }" @click="loadDevices">
          <i class="fas fa-sync-alt" :class="{ 'fa-spin': loading }"></i> 刷新设备
        </button>
      </div>
    </div>

    <!-- 概览指标 -->
    <div class="stats-cards">
      <div class="stat-card">
        <div class="stat-icon" style="background:linear-gradient(135deg,#5BA8D8,#3498DB)"><i class="fas fa-satellite-dish"></i></div>
        <div class="stat-info"><div class="stat-value">{{ devices.length }}</div><div class="stat-label">项圈设备总数</div></div>
      </div>
      <div class="stat-card">
        <div class="stat-icon" style="background:linear-gradient(135deg,#52B788,#40916C)"><i class="fas fa-wifi"></i></div>
        <div class="stat-info"><div class="stat-value">{{ countByState.online }}</div><div class="stat-label">在线设备</div></div>
      </div>
      <div class="stat-card">
        <div class="stat-icon" style="background:linear-gradient(135deg,#F4A261,#E76F51)"><i class="fas fa-clock"></i></div>
        <div class="stat-info"><div class="stat-value">{{ countByState.delayed }}</div><div class="stat-label">上报延迟</div></div>
      </div>
      <div class="stat-card">
        <div class="stat-icon" style="background:linear-gradient(135deg,#7B9FE0,#5A7EC0)"><i class="fas fa-battery-three-quarters"></i></div>
        <div class="stat-info"><div class="stat-value">{{ avgBatteryText }}</div><div class="stat-label">平均电量</div></div>
      </div>
    </div>

    <!-- 演示数据提示条 -->
    <div v-if="demoMode" class="demo-banner">
      <span><i class="fas fa-flask"></i> 当前展示为演示数据，仅用于界面预览，非真实设备上报</span>
      <button @click="exitDemo"><i class="fas fa-times"></i> 退出演示</button>
    </div>

    <!-- 空状态 -->
    <div v-if="!loading && !devices.length" class="device-empty">
      <div class="de-icon"><i class="fas fa-satellite-dish"></i></div>
      <h4>暂无项圈设备</h4>
      <p>请确认后端服务已启动、MQTT 设备已上报，或动物档案已绑定项圈。</p>
      <div class="de-actions">
        <button class="btn btn-primary" :class="{ loading: loading }" @click="loadDevices"><i class="fas fa-sync-alt"></i> 重新加载</button>
        <button class="btn btn-ghost" @click="loadDemo"><i class="fas fa-flask"></i> 填充演示数据</button>
      </div>
    </div>

    <template v-else>
      <!-- 工具栏 -->
      <div class="device-toolbar">
        <div class="search-box">
          <i class="fas fa-search"></i>
          <input v-model.trim="keyword" type="text" placeholder="搜索项圈号 / 绑定动物 ID" />
          <button v-if="keyword" class="search-clear" @click="keyword = ''" title="清空"><i class="fas fa-times-circle"></i></button>
        </div>
        <div class="segmented">
          <button v-for="f in statusFilters" :key="f.value" :class="{ active: statusFilter === f.value }" @click="statusFilter = f.value">
            {{ f.label }}<em>{{ countFor(f.value) }}</em>
          </button>
        </div>
        <div class="toolbar-right">
          <span class="result-tip">共 {{ filteredDevices.length }} 台</span>
          <div class="view-switch">
            <button :class="{ active: viewMode === 'card' }" title="卡片视图" @click="viewMode = 'card'"><i class="fas fa-th-large"></i></button>
            <button :class="{ active: viewMode === 'list' }" title="列表视图" @click="viewMode = 'list'"><i class="fas fa-list"></i></button>
          </div>
        </div>
      </div>

      <!-- 骨架屏 -->
      <div v-if="loading && !devices.length" class="device-grid">
        <div v-for="n in 3" :key="n" class="device-card skeleton">
          <div class="sk-line w60"></div><div class="sk-line w40"></div><div class="sk-block"></div>
        </div>
      </div>

      <!-- 卡片视图 -->
      <div v-else-if="viewMode === 'card'" class="device-grid">
        <article
          v-for="d in filteredDevices"
          :key="d.deviceId"
          class="device-card"
          :class="['is-' + onlineTag(d).key, { bound: !!d.boundAnimalId }]">
          <div class="dc-top">
            <div class="dc-ident">
              <span class="dc-avatar"><i class="fas fa-satellite"></i></span>
              <div class="dc-ident-text">
                <div class="dc-name">{{ d.deviceId }}</div>
                <div class="dc-sub">
                  <template v-if="d.boundAnimalId">
                    <i :class="speciesIcon(d.species)"></i> 已绑定 {{ d.boundAnimalId }}
                  </template>
                  <template v-else><i class="fas fa-link-slash"></i> 空闲待绑定</template>
                </div>
              </div>
            </div>
            <span class="dc-state" :class="'is-' + onlineTag(d).key">
              <i class="fas fa-circle"></i>{{ onlineTag(d).text }}
            </span>
          </div>

          <div class="dc-metrics">
            <div class="dc-metric">
              <div class="dc-metric-head">
                <span><i class="fas fa-battery-half"></i> 电量</span>
                <b :style="{ color: batteryColor(d.batteryLevel) }">{{ batteryText(d) }}</b>
              </div>
              <div class="meter"><span :style="{ width: batteryPct(d.batteryLevel) + '%', background: batteryGradient(d.batteryLevel) }"></span></div>
            </div>
            <div class="dc-metric">
              <div class="dc-metric-head">
                <span><i class="fas fa-signal"></i> 信号</span>
                <b>{{ signalText(d) }}</b>
              </div>
              <div class="bars" :title="'信号强度 ' + signalText(d)">
                <i v-for="n in 4" :key="n" :class="{ on: n <= signalLevel(d.signalStrength) }" :style="{ height: (6 + n * 3) + 'px' }"></i>
              </div>
            </div>
          </div>

          <div class="dc-meta">
            <span><i class="fas fa-clock"></i> {{ relativeTime(d.lastReportTime) }}</span>
            <span v-if="d.species" class="sp-badge" :class="d.species === 'sheep' ? 'sp-sheep' : 'sp-cow'">
              {{ speciesText(d.species) }}
            </span>
          </div>

          <div class="dc-foot">
            <button class="mini-btn primary" @click="openBindDialog(d)"><i class="fas fa-link"></i> 绑定/换绑</button>
            <button class="mini-btn danger" :disabled="!d.boundAnimalId" @click="confirmUnbind(d)"><i class="fas fa-unlink"></i> 解绑</button>
          </div>
        </article>
      </div>

      <!-- 列表视图 -->
      <div v-else class="table-container elevation device-table">
        <el-table v-loading="loading" :data="filteredDevices" style="width: 100%">
          <el-table-column prop="deviceId" label="项圈号" min-width="150">
            <template slot-scope="scope">
              <span class="device-id-cell"><i class="fas fa-satellite"></i> {{ scope.row.deviceId }}</span>
            </template>
          </el-table-column>
          <el-table-column label="电量" width="150" align="center">
            <template slot-scope="scope">
              <div v-if="hasValue(scope.row.batteryLevel)" class="cell-battery">
                <div class="meter sm"><span :style="{ width: batteryPct(scope.row.batteryLevel) + '%', background: batteryGradient(scope.row.batteryLevel) }"></span></div>
                <b :style="{ color: batteryColor(scope.row.batteryLevel) }">{{ scope.row.batteryLevel }}%</b>
              </div>
              <span v-else class="text-muted">--</span>
            </template>
          </el-table-column>
          <el-table-column label="信号强度" width="140" align="center">
            <template slot-scope="scope">
              <div v-if="hasValue(scope.row.signalStrength)" class="cell-signal">
                <div class="bars sm"><i v-for="n in 4" :key="n" :class="{ on: n <= signalLevel(scope.row.signalStrength) }" :style="{ height: (4 + n * 2) + 'px' }"></i></div>
                <span>{{ scope.row.signalStrength }}</span>
              </div>
              <span v-else class="text-muted">--</span>
            </template>
          </el-table-column>
          <el-table-column label="最后上报时间" min-width="170">
            <template slot-scope="scope">
              <div v-if="scope.row.lastReportTime" class="cell-time">
                <div>{{ formatTime(scope.row.lastReportTime) }}</div>
                <em>{{ relativeTime(scope.row.lastReportTime) }}</em>
              </div>
              <span v-else class="text-muted">从未上报</span>
            </template>
          </el-table-column>
          <el-table-column label="在线状态" width="110" align="center">
            <template slot-scope="scope">
              <span class="dc-state inline" :class="'is-' + onlineTag(scope.row).key"><i class="fas fa-circle"></i>{{ onlineTag(scope.row).text }}</span>
            </template>
          </el-table-column>
          <el-table-column label="绑定动物" min-width="150">
            <template slot-scope="scope">
              <div v-if="scope.row.boundAnimalId" class="cell-bound">
                <span class="device-id-cell">{{ scope.row.boundAnimalId }}</span>
                <span class="sp-badge" :class="scope.row.species === 'sheep' ? 'sp-sheep' : 'sp-cow'">{{ speciesText(scope.row.species) }}</span>
              </div>
              <span v-else class="text-muted">未绑定</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="220" align="center" fixed="right">
            <template slot-scope="scope">
              <button class="mini-btn primary" @click="openBindDialog(scope.row)"><i class="fas fa-link"></i> 绑定/换绑</button>
              <button class="mini-btn danger" :disabled="!scope.row.boundAnimalId" @click="confirmUnbind(scope.row)"><i class="fas fa-unlink"></i> 解绑</button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </template>

    <!-- 绑定/换绑对话框 -->
    <el-dialog :title="'绑定 / 换绑 · 项圈 ' + (bindDialog.deviceId || '')" :visible.sync="bindDialog.visible" width="520px" :close-on-click-modal="false" custom-class="ym-dialog">
      <div class="bind-summary">
        <div class="bs-item">
          <span class="bs-label"><i class="fas fa-satellite"></i> 项圈设备</span>
          <b class="bs-value">{{ bindDialog.deviceId }}</b>
        </div>
        <i class="fas fa-arrow-right-long bs-arrow"></i>
        <div class="bs-item">
          <span class="bs-label"><i class="fas fa-paw"></i> 当前绑定</span>
          <b class="bs-value">
            <template v-if="bindDialog.currentAnimal">
              {{ bindDialog.currentAnimal }}
              <span class="sp-badge" :class="bindDialog.currentSpecies === 'sheep' ? 'sp-sheep' : 'sp-cow'">{{ speciesText(bindDialog.currentSpecies) }}</span>
            </template>
            <span v-else class="text-muted">未绑定</span>
          </b>
        </div>
      </div>
      <el-form label-width="90px" style="margin-top: 18px">
        <el-form-item label="选择动物">
          <el-select v-model="bindDialog.animalId" filterable placeholder="请选择未绑定项圈的动物" style="width: 100%">
            <el-option
              v-for="a in bindDialog.candidates"
              :key="a.animalId"
              :label="a.animalId + '（' + speciesText(a.species) + '）'"
              :value="a.animalId" />
          </el-select>
        </el-form-item>
      </el-form>
      <div class="dialog-tip"><i class="fas fa-circle-info"></i> 同一项圈既可用于牛也可用于羊；换绑后旧动物的项圈绑定将自动解除。</div>
      <div slot="footer">
        <el-button @click="bindDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="bindDialog.submitting" :disabled="!bindDialog.animalId" @click="submitBind">确认绑定</el-button>
      </div>
    </el-dialog>
  </div>
</template>

<script>
import { API_CONFIG } from '../../utils/config.js'

const SPECIES_MAP = { cow: '牛', cattle: '牛', sheep: '羊' }

export default {
  name: 'DeviceTab',
  data() {
    return {
      loading: false,
      devices: [],
      keyword: '',
      statusFilter: 'all',
      viewMode: 'card',
      demoMode: false,
      statusFilters: [
        { label: '全部', value: 'all' },
        { label: '在线', value: 'online' },
        { label: '延迟', value: 'delayed' },
        { label: '离线', value: 'offline' },
        { label: '已绑定', value: 'bound' },
        { label: '空闲', value: 'free' }
      ],
      bindDialog: {
        visible: false,
        deviceId: '',
        currentAnimal: '',
        currentSpecies: '',
        candidates: [],
        animalId: '',
        submitting: false
      }
    }
  },
  computed: {
    filteredDevices() {
      let list = this.devices
      const kw = this.keyword.toLowerCase()
      if (kw) {
        list = list.filter(d =>
          String(d.deviceId || '').toLowerCase().includes(kw) ||
          String(d.boundAnimalId || '').toLowerCase().includes(kw)
        )
      }
      if (this.statusFilter === 'bound') return list.filter(d => !!d.boundAnimalId)
      if (this.statusFilter === 'free') return list.filter(d => !d.boundAnimalId)
      if (this.statusFilter !== 'all') return list.filter(d => this.onlineTag(d).key === this.statusFilter)
      return list
    },
    countByState() {
      const c = { online: 0, delayed: 0, offline: 0 }
      this.devices.forEach(d => { c[this.onlineTag(d).key]++ })
      return c
    },
    avgBatteryText() {
      const valid = this.devices.map(d => Number(d.batteryLevel)).filter(n => isFinite(n))
      if (!valid.length) return '--'
      return Math.round(valid.reduce((s, n) => s + n, 0) / valid.length) + '%'
    }
  },
  created() {
    this.loadDevices({ silent: true })
  },
  methods: {
    async request(url, options = {}) {
      const { data, ...request } = options
      const res = await fetch(API_CONFIG.BASE_URL + url, {
        ...request,
        signal: AbortSignal.timeout(10000),
        body: data ? JSON.stringify(data) : undefined
      })
      const result = await res.json().catch(() => null)
      if (!res.ok) throw new Error(result?.message || '设备请求失败（' + res.status + '）')
      return result
    },
    async loadDevices({ silent = false } = {}) {
      this.loading = true
      try {
        const data = await this.request('/devices')
        this.devices = Array.isArray(data) ? data : []
        this.demoMode = false
        if (!silent) this.$emit('notify', 'success', '设备加载成功', `共 ${this.devices.length} 个项圈设备`)
      } catch (e) {
        this.devices = []
        this.$emit('notify', 'error', '设备加载失败', (e.response && e.response.data && e.response.data.message) || e.message || '请确认后端已启动')
      } finally {
        this.loading = false
      }
    },
    /* ====== 状态与度量 ====== */
    hasValue(v) {
      return v !== null && v !== undefined && v !== ''
    },
    onlineTag(row) {
      if (!row.lastReportTime) return { key: 'offline', text: '离线' }
      const t = new Date(row.lastReportTime).getTime()
      if (isNaN(t)) return { key: 'offline', text: '离线' }
      const diff = Date.now() - t
      if (diff < 5 * 60 * 1000) return { key: 'online', text: '在线' }
      if (diff < 30 * 60 * 1000) return { key: 'delayed', text: '延迟' }
      return { key: 'offline', text: '离线' }
    },
    countFor(filter) {
      if (filter === 'all') return this.devices.length
      if (filter === 'bound') return this.devices.filter(d => !!d.boundAnimalId).length
      if (filter === 'free') return this.devices.filter(d => !d.boundAnimalId).length
      return this.countByState[filter] || 0
    },
    batteryPct(v) {
      const n = Number(v)
      if (!isFinite(n)) return 0
      return Math.max(0, Math.min(100, n))
    },
    batteryColor(v) {
      const n = Number(v)
      if (!isFinite(n)) return '#9AAAB8'
      if (n >= 60) return '#40916C'
      if (n >= 20) return '#E76F51'
      return '#C0392B'
    },
    batteryGradient(v) {
      const n = Number(v)
      if (!isFinite(n)) return 'linear-gradient(90deg,#C6D2DD,#9AAAB8)'
      if (n >= 60) return 'linear-gradient(90deg,#52B788,#40916C)'
      if (n >= 20) return 'linear-gradient(90deg,#F4A261,#E76F51)'
      return 'linear-gradient(90deg,#E07070,#C0392B)'
    },
    batteryText(row) {
      return this.hasValue(row.batteryLevel) ? row.batteryLevel + '%' : '--'
    },
    signalText(row) {
      return this.hasValue(row.signalStrength) ? row.signalStrength : '--'
    },
    /* 兼容 0~31 的 RSSI 与 0~100 的百分比两类取值 */
    signalLevel(v) {
      const n = Number(v)
      if (!isFinite(n) || n <= 0) return 0
      if (n <= 31) return n >= 24 ? 4 : n >= 16 ? 3 : n >= 8 ? 2 : 1
      return n >= 75 ? 4 : n >= 50 ? 3 : n >= 25 ? 2 : 1
    },
    speciesText(species) {
      return SPECIES_MAP[species] || species || '未知'
    },
    speciesIcon(species) {
      return species === 'sheep' ? 'fas fa-paw' : 'fas fa-cow'
    },
    formatTime(iso) {
      if (!iso) return ''
      const t = new Date(iso)
      if (isNaN(t.getTime())) return iso
      const p = n => String(n).padStart(2, '0')
      return `${t.getFullYear()}-${p(t.getMonth() + 1)}-${p(t.getDate())} ${p(t.getHours())}:${p(t.getMinutes())}:${p(t.getSeconds())}`
    },
    relativeTime(iso) {
      if (!iso) return '从未上报'
      const t = new Date(iso).getTime()
      if (isNaN(t)) return '从未上报'
      const diff = Date.now() - t
      if (diff < 0) return '刚刚'
      if (diff < 60 * 1000) return '刚刚'
      if (diff < 60 * 60 * 1000) return Math.floor(diff / 60000) + ' 分钟前'
      if (diff < 24 * 60 * 60 * 1000) return Math.floor(diff / 3600000) + ' 小时前'
      if (diff < 30 * 24 * 60 * 60 * 1000) return Math.floor(diff / 86400000) + ' 天前'
      return this.formatTime(iso).slice(0, 10)
    },
    /* ====== 演示数据 ====== */
    loadDemo() {
      const now = Date.now()
      const mk = (min, o) => ({ lastReportTime: new Date(now - min * 60000).toISOString(), ...o })
      this.devices = [
        mk(0.6, { deviceId: 'YM-C-1024', batteryLevel: 92, signalStrength: 27, boundAnimalId: 'NO.001', species: 'cow' }),
        mk(1.5, { deviceId: 'YM-C-1025', batteryLevel: 68, signalStrength: 21, boundAnimalId: 'NO.002', species: 'cow' }),
        mk(3.2, { deviceId: 'YM-S-2071', batteryLevel: 47, signalStrength: 14, boundAnimalId: 'NO.008', species: 'sheep' }),
        mk(12, { deviceId: 'YM-S-2072', batteryLevel: 23, signalStrength: 9, boundAnimalId: 'NO.009', species: 'sheep' }),
        mk(48, { deviceId: 'YM-C-1026', batteryLevel: 15, signalStrength: 4, boundAnimalId: null, species: null }),
        { deviceId: 'YM-S-2073', batteryLevel: null, signalStrength: null, lastReportTime: null, boundAnimalId: null, species: null }
      ]
      this.demoMode = true
      this.$emit('notify', 'info', '演示数据已填充', '仅用于界面预览，请连接后端获取真实设备')
    },
    exitDemo() {
      this.demoMode = false
      this.devices = []
      this.loadDevices()
    },
    /* ====== 绑定 / 解绑 ====== */
    async openBindDialog(row) {
      this.bindDialog.visible = true
      this.bindDialog.deviceId = row.deviceId
      this.bindDialog.currentAnimal = row.boundAnimalId || ''
      this.bindDialog.currentSpecies = row.species || ''
      this.bindDialog.animalId = ''
      this.bindDialog.candidates = []
      try {
        const data = await this.request(`/devices/candidates?deviceId=${encodeURIComponent(row.deviceId)}`)
        this.bindDialog.candidates = Array.isArray(data) ? data : []
      } catch (e) {
        this.$emit('notify', 'error', '候选动物加载失败', e.message || '请确认后端已启动')
      }
    },
    async submitBind() {
      if (!this.bindDialog.animalId) return
      this.bindDialog.submitting = true
      try {
        const data = await this.request(`/devices/${encodeURIComponent(this.bindDialog.deviceId)}/bind`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          data: { animalId: this.bindDialog.animalId }
        })
        if (data && data.success) {
          this.$message.success(`绑定成功：项圈 ${data.deviceId} -> ${data.animalId}（${this.speciesText(data.species)}）`)
          this.bindDialog.visible = false
          this.loadDevices()
        } else {
          this.$message.error((data && data.message) || '绑定失败')
        }
      } catch (e) {
        this.$message.error((e.response && e.response.data && e.response.data.message) || e.message || '绑定失败')
      } finally {
        this.bindDialog.submitting = false
      }
    },
    confirmUnbind(row) {
      this.$confirm(`确定解绑项圈 ${row.deviceId} 与动物 ${row.boundAnimalId} 的绑定关系？`, '解绑确认', {
        confirmButtonText: '确认解绑',
        cancelButtonText: '取消',
        type: 'warning'
      }).then(async () => {
        try {
          const data = await this.request(`/devices/${encodeURIComponent(row.deviceId)}/unbind`, { method: 'POST' })
          if (data && data.success) {
            this.$message.success(`解绑成功：项圈 ${data.deviceId} 已空闲`)
            this.loadDevices()
          } else {
            this.$message.error((data && data.message) || '解绑失败')
          }
        } catch (e) {
          this.$message.error((e.response && e.response.data && e.response.data.message) || e.message || '解绑失败')
        }
      }).catch(() => {})
    }
  }
}
</script>

<style scoped>
/* ============ 工具栏 ============ */
.device-toolbar {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  background: var(--bg-card);
  border: 1px solid var(--border-color);
  border-radius: var(--border-radius);
  padding: 12px 16px;
  margin-bottom: 18px;
  box-shadow: var(--card-shadow-light);
}
.search-box {
  position: relative;
  display: flex;
  align-items: center;
  min-width: 240px;
  flex: 1 1 240px;
  max-width: 340px;
  background: var(--surface-soft);
  border: 1.5px solid var(--surface-line);
  border-radius: var(--radius-pill);
  padding: 0 14px;
  transition: var(--transition);
}
.search-box:focus-within {
  border-color: var(--primary-color);
  background: #fff;
  box-shadow: var(--ring-primary);
}
.search-box > i { color: var(--text-muted); font-size: 13px; }
.search-box input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  padding: 9px 10px;
  font-size: 13px;
  color: var(--text-primary);
  font-family: inherit;
}
.search-box input::placeholder { color: var(--text-muted); }
.search-clear { border: none; background: none; cursor: pointer; color: var(--text-muted); font-size: 14px; padding: 2px; }
.search-clear:hover { color: var(--danger-color); }

.segmented {
  display: flex;
  gap: 4px;
  padding: 4px;
  background: var(--surface-soft);
  border: 1px solid var(--surface-line);
  border-radius: var(--radius-pill);
}
.segmented button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: 13px;
  font-family: inherit;
  padding: 6px 14px;
  border-radius: var(--radius-pill);
  cursor: pointer;
  transition: var(--transition);
}
.segmented button em {
  font-style: normal;
  font-size: 11px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: var(--radius-pill);
  background: rgba(91,168,216,0.16);
  color: var(--primary-dark);
}
.segmented button:hover:not(.active) { background: rgba(91,168,216,0.1); color: var(--primary-dark); }
.segmented button.active {
  background: linear-gradient(135deg, var(--primary-color), var(--primary-dark));
  color: #fff;
  box-shadow: 0 3px 10px rgba(91,168,216,0.32);
}
.segmented button.active em { background: rgba(255,255,255,0.26); color: #fff; }

.toolbar-right { display: flex; align-items: center; gap: 12px; margin-left: auto; }
.result-tip { font-size: 12px; color: var(--text-muted); white-space: nowrap; }
.view-switch {
  display: flex;
  gap: 2px;
  padding: 3px;
  background: var(--surface-soft);
  border: 1px solid var(--surface-line);
  border-radius: var(--radius-sm);
}
.view-switch button {
  width: 30px; height: 28px;
  border: none; background: transparent; cursor: pointer;
  border-radius: 6px; color: var(--text-muted); font-size: 13px;
  transition: var(--transition);
}
.view-switch button:hover { color: var(--primary-dark); }
.view-switch button.active { background: #fff; color: var(--primary-dark); box-shadow: var(--shadow-xs); }

/* ============ 演示提示 ============ */
.demo-banner {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding: 10px 16px; margin-bottom: 18px;
  background: var(--state-warn-soft);
  border: 1px solid rgba(244,162,97,0.35);
  border-radius: var(--border-radius);
  color: #8a5a20; font-size: 13px;
}
.demo-banner button {
  border: 1px solid rgba(244,162,97,0.6); background: #fff; color: #8a5a20;
  border-radius: var(--radius-pill); padding: 4px 12px; font-size: 12px; cursor: pointer; transition: var(--transition);
}
.demo-banner button:hover { background: #fff6ea; }

/* ============ 空状态 ============ */
.device-empty {
  text-align: center;
  padding: 56px 24px;
  background: var(--bg-card);
  border: 1px dashed var(--surface-line-strong);
  border-radius: var(--border-radius);
  box-shadow: var(--card-shadow-light);
}
.de-icon {
  width: 74px; height: 74px; margin: 0 auto 18px;
  border-radius: 22px;
  display: flex; align-items: center; justify-content: center;
  font-size: 30px; color: #fff;
  background: linear-gradient(135deg, var(--primary-color), var(--primary-dark));
  box-shadow: 0 10px 26px rgba(91,168,216,0.32);
}
.device-empty h4 { font-size: 17px; color: var(--text-primary); margin-bottom: 8px; }
.device-empty p { font-size: 13px; color: var(--text-muted); margin-bottom: 20px; }
.de-actions { display: flex; gap: 10px; justify-content: center; flex-wrap: wrap; }
.btn-ghost {
  background: rgba(91,168,216,0.08);
  color: var(--primary-dark);
  border: 1px dashed var(--surface-line-strong);
}
.btn-ghost:hover { background: rgba(91,168,216,0.16); transform: translateY(-1px); }

/* ============ 设备卡片 ============ */
.device-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(310px, 1fr));
  gap: 18px;
}
.device-card {
  position: relative;
  background: var(--bg-card);
  border: 1px solid var(--border-color);
  border-radius: var(--border-radius);
  padding: 18px;
  box-shadow: var(--card-shadow-light);
  transition: var(--transition);
  overflow: hidden;
}
.device-card::before {
  content: '';
  position: absolute; left: 0; top: 0; bottom: 0; width: 4px;
  background: var(--state-offline);
  transition: var(--transition);
}
.device-card.is-online::before { background: linear-gradient(180deg, var(--state-online), #40916C); }
.device-card.is-delayed::before { background: linear-gradient(180deg, var(--state-warn), #E76F51); }
.device-card:hover { transform: translateY(-4px); box-shadow: var(--card-shadow-hover); border-color: var(--surface-line-strong); }

.dc-top { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 16px; }
.dc-ident { display: flex; align-items: center; gap: 11px; min-width: 0; }
.dc-avatar {
  width: 40px; height: 40px; flex-shrink: 0;
  border-radius: 12px; display: flex; align-items: center; justify-content: center;
  color: #fff; font-size: 16px;
  background: linear-gradient(135deg, var(--primary-color), var(--primary-dark));
  box-shadow: 0 4px 12px rgba(91,168,216,0.28);
}
.device-card.is-delayed .dc-avatar { background: linear-gradient(135deg, #F4A261, #E76F51); box-shadow: 0 4px 12px rgba(244,162,97,0.3); }
.device-card.is-offline .dc-avatar { background: linear-gradient(135deg, #B9C7D3, #8E9FAD); box-shadow: none; }
.dc-ident-text { min-width: 0; }
.dc-name {
  font-family: var(--font-mono);
  font-size: 15px; font-weight: 700; color: var(--text-primary);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.dc-sub { font-size: 12px; color: var(--text-muted); margin-top: 3px; display: flex; align-items: center; gap: 5px; }
.dc-sub i { font-size: 11px; color: var(--primary-color); }

.dc-state {
  display: inline-flex; align-items: center; gap: 6px;
  flex-shrink: 0;
  padding: 4px 11px; border-radius: var(--radius-pill);
  font-size: 12px; font-weight: 700;
  background: var(--state-offline-soft); color: #63798C;
}
.dc-state i { font-size: 7px; }
.dc-state.is-online { background: var(--state-online-soft); color: #2F7A57; }
.dc-state.is-online i { animation: pulse 2s infinite; }
.dc-state.is-delayed { background: var(--state-warn-soft); color: #A9622E; }

.dc-metrics { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 14px; }
.dc-metric-head {
  display: flex; align-items: center; justify-content: space-between;
  font-size: 12px; color: var(--text-secondary); margin-bottom: 7px;
}
.dc-metric-head span { display: inline-flex; align-items: center; gap: 5px; }
.dc-metric-head span i { font-size: 11px; color: var(--primary-color); }
.dc-metric-head b { font-size: 13px; color: var(--text-primary); font-family: var(--font-mono); }

.meter {
  height: 7px; border-radius: var(--radius-pill);
  background: rgba(91,168,216,0.12);
  overflow: hidden;
}
.meter span { display: block; height: 100%; border-radius: var(--radius-pill); transition: width 0.5s var(--ease-out); }
.meter.sm { height: 6px; width: 64px; }

.bars { display: flex; align-items: flex-end; gap: 3px; height: 18px; }
.bars i { width: 5px; border-radius: 2px; background: rgba(91,168,216,0.18); transition: var(--transition); }
.bars i.on { background: linear-gradient(180deg, var(--primary-light), var(--primary-dark)); }
.bars.sm { height: 14px; }
.bars.sm i { width: 4px; }

.dc-meta {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 10px 0 0; margin-bottom: 14px;
  border-top: 1px dashed var(--surface-line);
  font-size: 12px; color: var(--text-muted);
}
.dc-meta span { display: inline-flex; align-items: center; gap: 6px; }

.sp-badge {
  display: inline-flex; align-items: center;
  padding: 1px 8px; border-radius: var(--radius-pill);
  font-size: 11px; font-weight: 700;
  background: var(--state-online-soft); color: #2F7A57;
}
.sp-badge.sp-sheep { background: rgba(244,162,97,0.16); color: #A9622E; }

.dc-foot { display: flex; gap: 10px; }
.mini-btn {
  flex: 1;
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  padding: 8px 12px; border-radius: var(--radius-sm);
  font-size: 13px; font-family: inherit; font-weight: 600;
  cursor: pointer; transition: var(--transition);
  border: 1px solid transparent;
}
.mini-btn.primary { background: rgba(91,168,216,0.1); color: var(--primary-dark); border-color: var(--surface-line-strong); }
.mini-btn.primary:hover { background: linear-gradient(135deg, var(--primary-color), var(--primary-dark)); color: #fff; border-color: transparent; box-shadow: 0 4px 14px rgba(91,168,216,0.35); }
.mini-btn.danger { background: rgba(224,112,112,0.08); color: var(--danger-dark); border-color: rgba(224,112,112,0.28); }
.mini-btn.danger:hover:not(:disabled) { background: linear-gradient(135deg, #E07070, #C0392B); color: #fff; border-color: transparent; box-shadow: 0 4px 14px rgba(224,112,112,0.35); }
.mini-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.mini-btn i { font-size: 11px; }

/* ============ 列表视图单元格 ============ */
.table-container.elevation { background: var(--bg-card); padding: 6px; box-shadow: var(--card-shadow-light); }
.device-id-cell { font-family: var(--font-mono); font-weight: 700; color: var(--primary-dark); }
.cell-battery { display: flex; align-items: center; justify-content: center; gap: 8px; }
.cell-battery b { font-family: var(--font-mono); font-size: 12px; min-width: 38px; text-align: right; }
.cell-signal { display: flex; align-items: center; justify-content: center; gap: 8px; }
.cell-signal span { font-family: var(--font-mono); font-size: 12px; color: var(--text-secondary); }
.cell-time { line-height: 1.4; }
.cell-time div { font-size: 13px; color: var(--text-secondary); }
.cell-time em { font-style: normal; font-size: 11px; color: var(--text-muted); }
.cell-bound { display: flex; align-items: center; gap: 8px; }
.dc-state.inline { padding: 3px 10px; font-size: 11px; }
.text-muted { color: var(--text-muted); }

/* ============ 骨架屏 ============ */
.device-card.skeleton { pointer-events: none; }
.sk-line, .sk-block {
  background: linear-gradient(90deg, rgba(91,168,216,0.08) 25%, rgba(91,168,216,0.16) 37%, rgba(91,168,216,0.08) 63%);
  background-size: 400% 100%;
  animation: skShine 1.4s ease infinite;
  border-radius: 6px;
}
.sk-line { height: 13px; margin-bottom: 10px; }
.sk-line.w60 { width: 60%; }
.sk-line.w40 { width: 40%; }
.sk-block { height: 60px; margin-top: 16px; }
@keyframes skShine { 0% { background-position: 100% 50%; } 100% { background-position: 0 50%; } }

/* ============ 对话框 ============ */
.bind-summary {
  display: flex; align-items: center; gap: 14px;
  padding: 14px 16px;
  background: var(--surface-soft);
  border: 1px solid var(--surface-line);
  border-radius: var(--radius-md);
}
.bs-item { flex: 1; display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.bs-label { font-size: 12px; color: var(--text-muted); display: inline-flex; align-items: center; gap: 6px; }
.bs-value { font-size: 14px; color: var(--text-primary); display: inline-flex; align-items: center; gap: 6px; }
.bs-arrow { color: var(--primary-color); font-size: 15px; }
.dialog-tip {
  display: flex; align-items: flex-start; gap: 8px;
  font-size: 12px;
  color: #5A6B7D;
  background: rgba(91,168,216,0.07);
  border-radius: var(--radius-sm);
  padding: 10px 12px;
}
.dialog-tip i { color: var(--primary-color); margin-top: 1px; }

@media (max-width: 768px) {
  .device-grid { grid-template-columns: 1fr; }
  .search-box { max-width: none; }
  .segmented { overflow-x: auto; max-width: 100%; }
  .toolbar-right { margin-left: 0; width: 100%; justify-content: space-between; }
}
</style>

<template>
  <div class="pasture-home">
    <div class="field-hero">
      <div class="field-welcome">
        <div class="field-date"><i class="fas fa-calendar-days"></i>{{ date }}</div>
        <h1>牧场概览</h1>
        <p v-if="!connected">{{ busy ? '正在连接监测服务…' : '服务未连接，请刷新后再查看畜群状态。' }}</p>
        <p v-else-if="!animals.length">等待接入畜群档案和项圈数据。</p>
        <p v-else-if="attention.length">有 <b>{{ attention.length }}</b> 只动物出现异常，请优先查看。</p>
        <p v-else>已接入 {{ animals.length }} 只动物，当前没有异常提醒。</p>
        <button v-if="attention.length" class="field-button" @click="viewAlerts">查看异常 <i class="fas fa-arrow-down"></i></button>
        <router-link v-else class="field-button" to="/pasture/location">查看北斗定位 <i class="fas fa-arrow-right"></i></router-link>
      </div>
    </div>
    <div class="field-stats">
      <button v-for="item in counts" :key="item.id" :class="{ selected: filter === item.id }" @click="choose(item.id)">
        <span :class="'field-stat-icon ' + item.id"><i class="fas" :class="'fa-' + item.icon"></i></span>
        <span><span>{{ item.name }}</span><strong>{{ item.count }}<small>只</small></strong></span>
        <i class="fas fa-angle-right"></i>
      </button>
    </div>
    <div ref="list" class="herd-section">
      <div class="herd-heading">
        <div>
          <h2>畜群实况</h2>
          <p>{{ updated === '--:--:--' ? '等待首次更新' : '最近更新 ' + updated }}</p>
        </div>
        <div class="herd-tools">
          <label class="herd-search"><i class="fas fa-magnifying-glass"></i>
            <input v-model.trim="query" type="search" placeholder="搜索编号、行为或姿态" aria-label="搜索编号、行为或姿态" />
          </label>
          <select v-model="order" aria-label="排序">
            <option value="status">异常优先</option>
            <option value="id">按编号</option>
            <option value="healthScore">健康分从高到低</option>
            <option value="temperature">体温从高到低</option>
          </select>
          <button aria-label="刷新畜群" title="刷新畜群" :disabled="busy" @click="$emit('refresh')"><i class="fas fa-rotate" :class="{ 'fa-spin': busy }"></i></button>
        </div>
      </div>
      <div v-if="!matches.length" class="work-empty">
        <i class="fas fa-seedling"></i>
        <p>{{ !animals.length ? (busy ? '正在读取畜群数据…' : '暂无畜群数据') : '没有符合条件的动物' }}</p>
        <button v-if="query || filter !== 'all'" class="work-text" @click="choose('all')">查看全部</button>
      </div>
      <div v-else class="herd-list">
        <article v-for="animal in matches.slice(0, limit)" :key="animal.id" class="herd-card">
          <div class="herd-id">
            <span class="herd-species"><i class="fas" :class="species(animal) === '牛' ? 'fa-cow' : 'fa-paw'"></i></span>
            <div><h3>{{ animal.id }}</h3><small>{{ species(animal) }} · {{ animal.posture || '暂无姿态' }}</small></div>
            <span class="work-tag" :class="animal.status">{{ status(animal) }}</span>
          </div>
          <dl>
            <div><dt>体温</dt><dd>{{ temp(animal.temperature) }}</dd></div>
            <div><dt>心率</dt><dd>{{ value(animal.heartRate) }} <small>次/分</small></dd></div>
            <div><dt>步数</dt><dd>{{ value(animal.steps) }}</dd></div>
            <div><dt>行为</dt><dd>{{ animal.behavior || '未知' }}</dd></div>
          </dl>
          <footer><span>健康分 <strong>{{ value(animal.healthScore) }}</strong></span>
            <button class="work-text" @click="$emit('inspect', animal.id)">监测记录 <i class="fas fa-arrow-right"></i></button>
          </footer>
        </article>
      </div>
      <button v-if="limit < matches.length" class="work-more" @click="limit += 12">加载更多（{{ limit }} / {{ matches.length }}）</button>
    </div>
  </div>
</template>

<script>
export default {
  name: 'PastureHome',
  props: { animals: Array, busy: Boolean, updated: String, connected: Boolean },
  data: () => ({ query: '', order: 'status', filter: 'all', limit: 12 }),
  computed: {
    date() { return new Date().toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' }) },
    attention() { return this.animals.filter(a => a.status === 'alert') },
    counts() {
      return [
        { id: 'all', name: '全部动物', count: this.animals.length, icon: 'cow' },
        { id: 'normal', name: '状态正常', count: this.animals.filter(a => a.status === 'normal').length, icon: 'circle-check' },
        { id: 'alert', name: '异常提醒', count: this.attention.length, icon: 'triangle-exclamation' },
        { id: 'unknown', name: '待上报', count: this.animals.filter(a => a.status === 'unknown').length, icon: 'clock' }
      ]
    },
    matches() {
      const keyword = this.query.toLowerCase()
      return this.animals.filter(a => (this.filter === 'all' || a.status === this.filter) &&
        [a.id, a.behavior, a.posture, this.species(a)].some(v => String(v || '').toLowerCase().includes(keyword)))
        .sort((a, b) => {
          if (this.order === 'status' && a.status !== b.status) {
            const priority = { alert: 0, normal: 1, unknown: 2 }
            return priority[a.status] - priority[b.status]
          }
          if (this.order === 'healthScore' || this.order === 'temperature') return (b[this.order] ?? -1) - (a[this.order] ?? -1)
          return String(a.id).localeCompare(String(b.id), 'zh-CN', { numeric: true })
        })
    }
  },
  methods: {
    choose(id) { this.filter = id; this.query = ''; this.limit = 12 },
    viewAlerts() { this.choose('alert'); this.$refs.list.scrollIntoView({ block: 'start' }) },
    status(a) { return ({ normal: '正常', alert: '异常' })[a.status] || '待上报' },
    value(n) { return n == null || n === '' ? '—' : n },
    temp(n) { return n == null || n === '' ? '—' : Number(n).toFixed(1) + '°C' },
    species(a) {
      const type = String(a.type || a.animalType || '').toLowerCase()
      if (/cow|cattle|yak|牛/.test(type)) return '牛'
      return /sheep|goat|羊/.test(type) ? '羊' : '未分类'
    }
  }
}
</script>

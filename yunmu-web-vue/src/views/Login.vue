<template>
  <main class="entrance" :class="{ 'entrance-admin': isAdmin }">
    <section class="entrance-scene" aria-labelledby="scene-title">
      <Brand class="scene-brand" />
      <div class="scene-message">
        <div class="scene-label"><span></span> {{ isAdmin ? 'YUNMU / OPERATIONS' : 'YUNMU / FIELD MONITORING' }}</div>
        <h2 id="scene-title">{{ isAdmin ? '守住数据链路，' : '看见草场，' }}<br />{{ isAdmin ? '让监测持续在线。' : '读懂每一只。' }}</h2>
        <p>{{ isAdmin ? '集中管理项圈设备、监测数据与系统运行。' : '从一枚智能项圈，了解高原牛羊的行为、位置与健康。' }}</p>
      </div>
      <div class="scene-foot"><span><i class="fa-solid fa-mountain" aria-hidden="true"></i> 高原牛羊行为监测</span><span>牧场监测系统</span></div>
    </section>

    <section class="entrance-panel" aria-labelledby="login-title">
      <div class="entrance-top">
        <Brand class="mobile-brand" />
        <router-link class="entrance-switch" :to="other.login">
          {{ other.label }}入口 <i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i>
        </router-link>
      </div>

      <div class="entrance-content">
        <div class="entrance-tag"><i class="fa-solid" :class="isAdmin ? 'fa-shield-halved' : 'fa-seedling'" aria-hidden="true"></i> {{ space.label }}</div>
        <h1 id="login-title">{{ isAdmin ? '登录管理端' : '登录牧场工作台' }}</h1>
        <p class="entrance-intro">{{ isAdmin ? '登录后可管理项圈设备和监测数据。' : '登录后可查看畜群动态和异常提醒。' }}</p>

        <form class="entrance-form" @submit.prevent="submit" novalidate>
          <div v-if="error || expired" class="entrance-error" :role="error ? 'alert' : 'status'">
            <i class="fa-solid fa-circle-info" aria-hidden="true"></i> {{ error || '登录已过期，请重新登录。' }}
          </div>
          <label for="login-username">账号</label>
          <div class="entrance-field">
            <i class="fa-solid fa-user" aria-hidden="true"></i>
            <input id="login-username" ref="username" v-model.trim="username" name="username" maxlength="64" placeholder="请输入账号" autocomplete="username" required />
          </div>
          <label for="login-password">密码</label>
          <div class="entrance-field">
            <i class="fa-solid fa-lock" aria-hidden="true"></i>
            <input id="login-password" ref="password" v-model="password" name="password" :type="visible ? 'text' : 'password'" placeholder="请输入密码" autocomplete="current-password" required />
            <button type="button" class="entrance-eye" :aria-label="visible ? '隐藏密码' : '显示密码'" @click="visible = !visible">
              <i class="fa-solid" :class="visible ? 'fa-eye-slash' : 'fa-eye'" aria-hidden="true"></i>
            </button>
          </div>
          <button type="button" class="entrance-demo" :disabled="busy" @click="fillDemoCredentials">
            <span class="entrance-demo-title"><i class="fa-solid fa-wand-magic-sparkles" aria-hidden="true"></i> 一键填入演示账号</span>
            <span class="entrance-demo-credentials">admin / admin123</span>
          </button>
          <p v-if="demoNotice" class="entrance-demo-notice" role="status">{{ demoNotice }}</p>
          <button type="submit" class="entrance-submit" :disabled="busy">
            <span>{{ busy ? '正在验证…' : '登录' }}</span>
            <i class="fa-solid" :class="busy ? 'fa-spinner fa-spin' : 'fa-arrow-right'" aria-hidden="true"></i>
          </button>
        </form>
        <p class="entrance-help">忘记密码或需要开通账号？请联系系统管理员。</p>
      </div>

      <footer class="entrance-footer"><i class="fa-solid fa-shield-halved" aria-hidden="true"></i> 仅向已授权人员开放 <span>YUNMU INTELLIGENCE</span></footer>
    </section>
  </main>
</template>
<script>
import Brand from '../components/Brand.vue'
import { landingPath, workspaces, workspacePath } from '../router/workspaces.js'

export default {
  name: 'Login',
  components: { Brand },
  data: () => ({ username: '', password: '', visible: false, busy: false, error: '', demoNotice: '' }),
  computed: {
    expired() { return this.$route.query.expired === '1' && !this.username && !this.password },
    role() { return this.$route.meta.role },
    isAdmin() { return this.role === 'ADMIN' },
    space() { return workspaces[this.role] },
    other() { return workspaces[this.isAdmin ? 'USER' : 'ADMIN'] }
  },
  beforeRouteUpdate(to, from, next) {
    if (this.busy) return next(false)
    next()
  },
  watch: {
    role() { this.username = ''; this.password = ''; this.error = ''; this.demoNotice = ''; this.visible = false }
  },
  methods: {
    fillDemoCredentials() {
      if (this.busy) return
      this.username = 'admin'
      this.password = 'admin123'
      this.error = ''
      this.visible = false
      this.demoNotice = '演示账号已填入，请点击登录。'
      this.$nextTick(() => this.$refs.username && this.$refs.username.focus())
    },
    async submit() {
      if (this.busy) return
      this.error = ''
      this.demoNotice = ''
      if (!this.username || !this.password) {
        this.error = '请填写账号和密码。'
        this.$refs[this.username ? 'password' : 'username'].focus()
        return
      }
      this.busy = true
      try {
        const result = await this.$store.dispatch('auth/login', {
          username: this.username, password: this.password, portalRole: this.role
        })
        if (!result.success) { this.error = result.message; return }
        const requested = this.$route.query.next || (this.$route.query.tab ? workspacePath(this.role, this.$route.query.tab) : '')
        this.password = ''
        await this.$router.replace(landingPath(this.role, requested))
      } finally { this.busy = false }
    }
  }
}
</script>
<style src="../assets/css/login.css"></style>

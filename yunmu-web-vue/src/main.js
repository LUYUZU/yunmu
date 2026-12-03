import Vue from 'vue'
import ElementUI from 'element-ui'
import 'element-ui/lib/theme-chalk/index.css'
import Root from './Root.vue'
import router from './router'
import store from './store'
import { getToken, clearAuth } from './utils/auth.js'
import './assets/css/variables.css'
import './assets/css/base.css'
import './assets/css/components.css'
import './assets/css/dashboard.css'
import './assets/css/map.css'
import './assets/css/modules.css'
import './assets/css/responsive.css'

Vue.use(ElementUI, { size: 'medium' })
Vue.config.productionTip = false

/**
 * 全局 fetch 补丁：自动注入 Authorization: Bearer <token>，401 时清登录态并跳登录页。
 *
 * 仅对后端 API（含 /api 或同源相对路径）注入 token，避免误伤第三方资源；
 * /auth/login 本身不注入（登录前无 token），且 401 不触发跳转避免死循环。
 */
const API_RE = /\/api\/|^(\/|https?:)/
const origFetch = window.fetch
window.fetch = function (input, opts) {
  opts = opts || {}
  const url = typeof input === 'string' ? input : (input && input.url) || ''
  const token = getToken()
  if (token && API_RE.test(url)) {
    opts.headers = Object.assign({}, opts.headers || {}, { Authorization: 'Bearer ' + token })
  }
  return origFetch(input, opts).then(function (res) {
    if (res.status === 401 && !/\/auth\/login/.test(url)) {
      clearAuth()
      if (location.pathname !== '/login') location.href = '/login'
    }
    return res
  })
}

new Vue({
  router,
  store,
  render: h => h(Root)
}).$mount('#app')

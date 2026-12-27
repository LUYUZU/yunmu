import Vue from 'vue'
import '@fortawesome/fontawesome-free/css/fontawesome.min.css'
import '@fortawesome/fontawesome-free/css/solid.min.css'
import Root from './Root.vue'
import router from './router'
import store from './store'
import { getToken, getRole } from './utils/auth.js'
import { API_CONFIG } from './utils/config.js'
import { workspaces } from './router/workspaces.js'
import './assets/css/variables.css'
import './assets/css/base.css'
import './assets/css/components.css'
import './assets/css/dashboard.css'
import './assets/css/map.css'
import './assets/css/modules.css'
import './assets/css/responsive.css'
import './assets/css/workspace.css'
import './assets/css/swiftui.css'

Vue.config.productionTip = false

// Only the configured Java API receives login credentials.
const apiBase = new URL(API_CONFIG.BASE_URL.replace(/\/$/, '') + '/', location.origin)
const nativeFetch = window.fetch.bind(window)
// 多个请求同时收到 401 时，仅为同一会话核验一次，网络异常不清除会话。
let pendingCheck
function confirmInvalidSession(token) {
  if (pendingCheck?.token === token) return pendingCheck.promise
  const promise = nativeFetch(new URL('auth/me', apiBase), {
    headers: { Authorization: 'Bearer ' + token },
    cache: 'no-store',
    signal: AbortSignal.timeout(8000)
  }).then(res => res.status === 401).catch(() => false).finally(() => {
    if (pendingCheck?.token === token) pendingCheck = null
  })
  pendingCheck = { token, promise }
  return promise
}

window.fetch = async function (input, options) {
  const url = new URL(input instanceof Request ? input.url : input, location.href)
  const token = getToken()
  const protectedApi = url.origin === apiBase.origin && url.pathname.startsWith(apiBase.pathname)
    && url.pathname !== apiBase.pathname + 'auth/login'
  if (token && protectedApi) {
    const headers = new Headers(options?.headers || (input instanceof Request ? input.headers : undefined))
    headers.set('Authorization', 'Bearer ' + token)
    options = { ...options, headers }
  }
  const response = await nativeFetch(input, options)
  if (response.status === 401 && protectedApi && token && getToken() === token) {
    const invalid = url.pathname === apiBase.pathname + 'auth/me' || await confirmInvalidSession(token)
    if (!invalid || getToken() !== token) return response
    const path = workspaces[getRole()]?.login || '/login'
    const next = router.currentRoute.path
    store.dispatch('auth/logout')
    if (!router.currentRoute.meta.public) router.replace({ path, query: { expired: '1', next } })
  }
  return response
}

new Vue({
  router,
  store,
  render: h => h(Root)
}).$mount('#app')

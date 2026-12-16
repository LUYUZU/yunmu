import { getToken, getRole, getDisplayName, setAuth, clearAuth } from '../utils/auth.js'
import { API_CONFIG } from '../utils/config.js'

export default {
  namespaced: true,
  state: {
    token: getToken(),
    role: getRole(),
    displayName: getDisplayName()
  },
  getters: {
    isLoggedIn: s => !!s.token,
    isAdmin: s => s.role === 'ADMIN',
    role: s => s.role,
    displayName: s => s.displayName
  },
  mutations: {
    SET_AUTH(state, { token, role, displayName }) {
      state.token = token
      state.role = role
      state.displayName = displayName || ''
      setAuth(token, role, displayName)
    },
    CLEAR(state) {
      state.token = ''
      state.role = ''
      state.displayName = ''
      clearAuth()
    }
  },
  actions: {
    async login({ commit }, { username, password, portalRole }) {
      try {
        const res = await fetch(API_CONFIG.BASE_URL + '/auth/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username, password, portal: portalRole })
        })
        const data = await res.json().catch(() => null)
        if (res.ok && data?.success && data.token && ['ADMIN', 'USER'].includes(data.role)) {
          if (data.role !== portalRole) {
            return { message: data.role === 'ADMIN' ? '请使用管理端入口登录此账号。' : '请使用用户端入口登录此账号。' }
          }
          commit('SET_AUTH', data)
          return { success: true }
        }
        return { message: res.status === 401 ? '账号或密码不正确，请核对后重试。' : '登录服务暂时不可用，请稍后重试。' }
      } catch {
        return { message: '无法连接登录服务，请确认后端已启动后重试。' }
      }
    },
    logout({ commit }) {
      commit('CLEAR')
    }
  }
}
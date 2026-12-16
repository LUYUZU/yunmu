const TOKEN_KEY = 'yunmu_password_token'
const ROLE_KEY = 'yunmu_password_role'
const NAME_KEY = 'yunmu_password_display_name'

export function getToken() {
  try { return localStorage.getItem(TOKEN_KEY) || '' } catch { return '' }
}

export function getRole() {
  try { return localStorage.getItem(ROLE_KEY) || '' } catch { return '' }
}

export function getDisplayName() {
  try { return localStorage.getItem(NAME_KEY) || '' } catch { return '' }
}

export function setAuth(token, role, displayName) {
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(ROLE_KEY, role)
  localStorage.setItem(NAME_KEY, displayName || '')
}

export function clearAuth() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(ROLE_KEY)
  localStorage.removeItem(NAME_KEY)
}

export function isLoggedIn() {
  const token = getToken()
  if (!token) return false
  try {
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    return ['ADMIN', 'USER'].includes(payload.role) && payload.role === getRole() &&
      Number.isFinite(payload.exp) && payload.exp * 1000 > Date.now()
  } catch { return false }
}

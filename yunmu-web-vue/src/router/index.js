import Vue from 'vue'
import VueRouter from 'vue-router'
import Login from '../views/Login.vue'
import { getRole, isLoggedIn, clearAuth } from '../utils/auth.js'
import { landingPath, workspaces, workspacePages, workspacePath } from './workspaces.js'

Vue.use(VueRouter)

const loadWorkspace = () => import('../App.vue')
const routes = Object.entries(workspaces).flatMap(([role, space]) => [
  { path: space.login, name: role === 'ADMIN' ? 'admin-login' : 'login', component: Login, meta: { public: true, role } },
  ...workspacePages(role).map(page => ({
    path: workspacePath(role, page.id), component: loadWorkspace, meta: { role, page }
  }))
])
const router = new VueRouter({
  mode: 'history',
  routes: [
    ...routes,
    { path: '/', redirect: to => {
      const role = getRole()
      const space = workspaces[role]
      if (!isLoggedIn() || !space) return { path: '/login', query: to.hash ? { tab: to.hash.slice(1) } : {} }
      const page = workspacePages(role).find(p => '#' + p.id === to.hash)
      return page ? workspacePath(role, page.id) : space.root
    } },
    { path: '*', redirect: '/' }
  ],
  scrollBehavior(to, from, savedPosition) {
    return savedPosition || { x: 0, y: 0 }
  }
})

router.beforeEach((to, from, next) => {
  const role = getRole()
  const space = workspaces[role]
  const loggedIn = isLoggedIn() && !!space
  if (!loggedIn) {
    clearAuth()
    if (to.meta.public) return next()
    return next({ path: workspaces[to.meta.role].login, query: { next: to.path } })
  }
  if (to.meta.public || to.meta.role !== role) {
    return next(landingPath(role, to.query.next))
  }
  next()
})

router.afterEach(to => {
  const space = workspaces[to.meta.role]
  const label = to.meta.page ? to.meta.page.name : space.label + '登录'
  document.title = label + ' · 云牧智感'
})

export default router

<template>
  <div class="workspace" :class="[admin ? 'console' : 'pasture', { 'rail-small': compact }]">
    <a href="#workspace-main" class="skip-main">跳到主要内容</a>
    <aside v-if="admin" class="rail" :class="{ 'rail-open': open }" @keydown.esc="open = false">
      <router-link class="brand-link" :to="space.root"><Brand :caption="space.title" /></router-link>
      <button class="rail-close" aria-label="关闭导航" @click="open = false"><i class="fas fa-xmark"></i></button>
      <nav aria-label="管理端导航">
        <section v-for="group in space.groups" :key="group.label" class="rail-group">
          <h2>{{ group.label }}</h2>
          <router-link v-for="item in group.items" :key="item.id" :to="path(item.id)" :title="item.name"
            exact exact-active-class="chosen" @click.native="open = false">
            <i class="fas" :class="'fa-' + item.icon"></i><span>{{ item.name }}</span>
          </router-link>
        </section>
      </nav>
      <button class="rail-toggle" :aria-label="compact ? '展开侧栏' : '收起侧栏'" @click="compact = !compact">
        <i class="fas" :class="compact ? 'fa-angles-right' : 'fa-angles-left'"></i><span>收起侧栏</span>
      </button>
    </aside>
    <button v-if="admin && open" class="rail-mask" aria-label="收起导航" @click="open = false"></button>
    <div class="workspace-right">
      <header class="workspace-header">
        <div class="workspace-top">
          <template v-if="admin">
            <button class="rail-menu" aria-label="打开导航" @click="open = true"><i class="fas fa-bars"></i></button>
            <div class="workspace-crumb"><span>{{ space.title }} <i class="fas fa-angle-right"></i></span>{{ page.name }}</div>
          </template>
          <router-link v-else class="brand-link" :to="space.root"><Brand :caption="space.title" /></router-link>
          <div class="workspace-actions">
            <button class="workspace-connection" :class="{ online: connected }" @click="$emit('refresh')" title="重新检查连接并刷新数据">
              <span></span>{{ connected ? '服务已连接' : '服务未连接' }}
            </button>
            <span class="workspace-identity"><span>{{ space.initials }}</span>{{ displayName }}</span>
            <button class="workspace-out" title="退出登录" aria-label="退出登录" @click="$emit('logout')">
              <i class="fas fa-arrow-right-from-bracket"></i><span>退出</span>
            </button>
          </div>
        </div>
        <nav v-if="!admin" class="field-nav" aria-label="用户端导航">
          <router-link v-for="item in space.groups[0].items" :key="item.id" :to="path(item.id)" exact exact-active-class="chosen">
            <i class="fas" :class="'fa-' + item.icon"></i>{{ item.name }}
          </router-link>
        </nav>
      </header>
      <main id="workspace-main" class="workspace-main">
        <div v-if="page.id !== 'overview'" class="module-head">
          <h1>{{ page.name }}</h1>
          <p>{{ page.description }}</p>
        </div>
        <slot />
      </main>
    </div>
  </div>
</template>
<script>
import '../utils/element.js'
import Brand from './Brand.vue'
import { workspaces, workspacePath } from '../router/workspaces.js'

export default {
  components: { Brand },
  props: { connected: Boolean },
  data: () => ({ compact: false, open: false }),
  computed: {
    role() { return this.$route.meta.role },
    admin() { return this.role === 'ADMIN' },
    space() { return workspaces[this.role] },
    page() { return this.$route.meta.page },
    displayName() { return this.$store.getters['auth/displayName'] || (this.admin ? '管理员' : '饲养员') }
  },
  watch: {
    compact() { this.$nextTick(() => window.dispatchEvent(new Event('resize'))) },
    page() { this.open = false }
  },
  methods: {
    path(tab) { return workspacePath(this.role, tab) }
  }
}
</script>

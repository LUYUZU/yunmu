<template>
  <div class="ai-assistant">
    <!-- 头部 -->
    <header class="ai-header">
      <div class="ai-head-left">
        <div class="ai-logo" :class="{ thinking: loading }">
          <i class="fas fa-robot"></i>
          <span class="ai-logo-ring"></span>
        </div>
        <div class="ai-head-text">
          <h3>AI 助手</h3>
          <p>云牧智感 · 智能养殖问答与数据分析</p>
        </div>
      </div>
      <div class="ai-head-right">
        <span class="ai-status" :class="statusClass">
          <i :class="statusIcon"></i>{{ statusText }}
        </span>
        <button class="ai-icon-btn" :disabled="!messages.length" title="清空对话" @click="clearChat">
          <i class="fas fa-broom"></i>
        </button>
      </div>
    </header>

    <!-- 降级提示：区分「服务不可达」与「Key 未配置」 -->
    <div v-if="llmChecked && !llmAvailable" class="ai-degrade" :class="llmFailReason === 'unreachable' ? 'is-down' : 'is-nokey'">
      <i :class="llmFailReason === 'unreachable' ? 'fas fa-plug-circle-xmark' : 'fas fa-key'"></i>
      <div class="degrade-body">
        <strong>{{ degradeTitle }}</strong>
        <span>{{ degradeText }}</span>
      </div>
      <button class="degrade-retry" @click="checkLlm"><i class="fas fa-rotate"></i> 重试</button>
    </div>

    <!-- 消息区 -->
    <div class="ai-messages" ref="msgBox">
      <!-- 欢迎 / 快捷提问 -->
      <div v-if="!messages.length && !loading" class="ai-hero">
        <div class="hero-badge"><i class="fas fa-robot"></i><span class="hero-ring"></span></div>
        <h4>你好，我是云牧智感 AI 助手</h4>
        <p>我可以回答系统使用问题、解读监测数据、生成养殖日报，也可以直接输入你的问题。</p>
        <div class="hero-grid">
          <button v-for="s in suggestions" :key="s.prompt" class="hero-card" @click="useSuggestion(s)">
            <span class="hc-icon"><i :class="s.icon"></i></span>
            <span class="hc-text"><b>{{ s.title }}</b><em>{{ s.desc }}</em></span>
            <i class="fas fa-arrow-right hc-arrow"></i>
          </button>
        </div>
      </div>

      <!-- 对话记录 -->
      <div v-for="(m, i) in messages" :key="i" class="ai-msg" :class="m.role">
        <div class="ai-avatar" :class="m.role">
          <i :class="m.role === 'user' ? 'fas fa-user' : 'fas fa-robot'"></i>
        </div>
        <div class="ai-body">
          <div class="ai-bubble" :class="m.role">
            <div class="ai-md" v-html="renderMarkdown(m.content)"></div>
          </div>
          <span class="ai-meta">{{ m.role === 'user' ? '我' : 'AI 助手' }} · {{ m.time }}</span>
        </div>
      </div>

      <!-- 思考中 -->
      <div v-if="loading" class="ai-msg assistant">
        <div class="ai-avatar assistant"><i class="fas fa-robot"></i></div>
        <div class="ai-body">
          <div class="ai-bubble assistant ai-thinking">
            <span class="dot"></span><span class="dot"></span><span class="dot"></span>
            <em>正在分析中…</em>
          </div>
        </div>
      </div>
    </div>

    <!-- 输入区 -->
    <div class="ai-composer">
      <div v-if="errorMsg" class="ai-error"><i class="fas fa-circle-exclamation"></i> {{ errorMsg }}</div>
      <div class="composer-box">
        <textarea
          ref="ta"
          v-model="input"
          rows="1"
          maxlength="1000"
          placeholder="输入你的问题，例如：帮我解读今天的步数数据"
          :disabled="loading"
          @input="autoGrow"
          @keydown.enter.exact.prevent="sendMessage"></textarea>
        <button class="send-btn" :disabled="loading || !input.trim()" @click="sendMessage">
          <i :class="loading ? 'fas fa-spinner fa-spin' : 'fas fa-paper-plane'"></i>
          <span>{{ loading ? '生成中' : '发送' }}</span>
        </button>
      </div>
      <div class="composer-hint">
        <span><i class="fas fa-keyboard"></i> Enter 发送 · Shift + Enter 换行</span>
        <span>{{ input.length }} / 1000</span>
      </div>
    </div>
  </div>
</template>

<script>
import { API_CONFIG } from '../../utils/config.js'

export default {
  name: 'AiAssistantTab',
  data() {
    return {
      input: '',
      messages: [],
      loading: false,
      errorMsg: '',
      llmChecked: false,
      llmAvailable: false,
      llmFailReason: '',   // '' | 'unreachable' | 'not-configured' | 'unknown'
      llmDetail: '',
      suggestions: [
        { icon: 'fas fa-file-lines', title: '生成养殖日报', desc: '汇总今日监测数据与建议', prompt: '请根据当前监测数据生成一份今日养殖日报。' },
        { icon: 'fas fa-triangle-exclamation', title: '哪些动物需要关注', desc: '定位异常个体与预警原因', prompt: '当前有哪些动物状态异常？请给出可能原因和处理建议。' },
        { icon: 'fas fa-shoe-prints', title: '解读步数数据', desc: '分析活动量是否正常', prompt: '请帮我解读今天的步数统计数据，判断牲畜活动量是否正常。' },
        { icon: 'fas fa-satellite-dish', title: '项圈设备排查', desc: '电量、信号与绑定问题', prompt: '项圈设备电量低或信号弱时应该如何处理？' }
      ]
    }
  },
  computed: {
    statusClass() {
      if (!this.llmChecked) return 'probe'
      return this.llmAvailable ? 'ok' : 'fail'
    },
    statusIcon() {
      if (!this.llmChecked) return 'fas fa-circle-notch fa-spin'
      return this.llmAvailable ? 'fas fa-circle-check' : 'fas fa-circle-exclamation'
    },
    statusText() {
      if (!this.llmChecked) return '正在连接'
      if (this.llmAvailable) return '服务已连接'
      if (!this.$store.getters['auth/isAdmin']) return '暂不可用'
      if (this.llmFailReason === 'unreachable') return '服务未连接'
      return 'LLM 未配置'
    },
    /* 降级提示的标题与正文，按失败原因区分 */
    degradeTitle() {
      if (!this.$store.getters['auth/isAdmin']) return 'AI 助手暂不可用'
      if (this.llmFailReason === 'unreachable') return '后端服务未连接'
      if (this.llmFailReason === 'not-configured') return 'LLM API Key 未配置'
      return 'AI 服务暂不可用'
    },
    degradeText() {
      if (!this.$store.getters['auth/isAdmin']) return '请稍后重试。如仍无法使用，请联系系统管理员。'
      if (this.llmFailReason === 'unreachable') {
        const t = this.llmDetail || `无法连接 ${API_CONFIG.BASE_URL}`
        return `${t}。AI 助手需要 Java 后端（:8080）与 Python ML 服务（:5000）同时运行；若两者均已启动，请检查 llm/capabilities 网关是否可达。`
      }
      if (this.llmFailReason === 'not-configured') {
        return '后端已连接，但未检测到 LLM API Key。请在 yunmu-python/.env 中配置 DEEPSEEK_API_KEY 或 OPENAI_API_KEY 后重启 Python 服务。'
      }
      return this.llmDetail || '请稍后重试，或检查后端日志。'
    }
  },
  methods: {
    /* ====== LLM 能力探测：区分「后端不可达」与「LLM 未配置」 ====== */
    async checkLlm() {
      this.llmChecked = false
      this.llmFailReason = ''
      try {
        const r = await fetch(`${API_CONFIG.BASE_URL}/llm/capabilities`).catch(() => null)
        if (!r) {
          // fetch 抛出：网络层失败，后端大概率未启动
          this.llmFailReason = 'unreachable'
          this.llmAvailable = false
          this.llmDetail = `无法连接后端服务（${API_CONFIG.BASE_URL}），请确认 Java 后端已启动`
          return
        }
        if (r.ok) {
          const d = await r.json()
          this.llmAvailable = !!(d && d.available)
          if (!this.llmAvailable) {
            this.llmFailReason = 'not-configured'
            this.llmDetail = '后端已连接，但 LLM API Key 未配置'
          }
        } else if (r.status === 502 || r.status === 503 || r.status >= 500) {
          // 网关/上游错误：Java 没起来，或 Python 服务没起来
          this.llmFailReason = 'unreachable'
          this.llmAvailable = false
          this.llmDetail = `后端网关不可用（HTTP ${r.status}），请确认 Java 后端与 Python ML 服务均已启动`
        } else {
          this.llmFailReason = 'unknown'
          this.llmAvailable = false
          this.llmDetail = `探测 LLM 能力失败（HTTP ${r.status}）`
        }
      } catch (e) {
        this.llmFailReason = 'unreachable'
        this.llmAvailable = false
        this.llmDetail = `探测异常：${e.message || e}`
      } finally {
        this.llmChecked = true
      }
    },
    nowText() {
      const d = new Date()
      const p = n => String(n).padStart(2, '0')
      return `${p(d.getHours())}:${p(d.getMinutes())}`
    },
    push(role, content) {
      this.messages.push({ role, content, time: this.nowText() })
    },
    useSuggestion(s) {
      this.input = s.prompt
      this.$nextTick(() => { this.autoGrow(); this.sendMessage() })
    },
    async sendMessage() {
      const text = this.input.trim()
      if (!text || this.loading) return
      this.push('user', text)
      this.input = ''
      this.errorMsg = ''
      this.loading = true
      this.$nextTick(() => { this.autoGrow(); this.scrollToBottom() })
      try {
        // 将历史消息（不含刚发的这条、不含时间戳）透传给后端，实现多轮对话
        const history = this.messages.slice(0, -1).map(m => ({ role: m.role, content: m.content }))
        const r = await fetch(`${API_CONFIG.BASE_URL}/llm/chat`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ message: text, history })
        })
        if (r.ok) {
          const d = await r.json()
          if (d && d.success) {
            this.push('assistant', (d.reply || (d.data && d.data.reply) || d.message || '（空回复）'))
            if (this.messages.length > 40) this.messages = this.messages.slice(-40)
          } else {
            this.errorMsg = (d && d.error) || 'AI 回复失败，请稍后重试'
          }
        } else {
          // 非 2xx：优先展示后端给出的真实原因（Key 失效 / 额度不足 / 限流 / 超时 / 上游故障），
          // 不再统一显示无信息量的「LLM 网关调用失败」——那会让所有故障都长得一样，无从排查。
          let serverError = ''
          let reason = ''
          try {
            const d = await r.json()
            serverError = (d && d.error) || ''
            reason = (d && d.reason) || ''
          } catch (err) {
            // 响应体不是 JSON（例如网关直接返回 HTML 错误页），忽略
          }
          if (r.status === 503 && reason === 'not-configured') {
            // 只有「确实没配 Key」才把状态徽标改为未配置；
            // 额度不足等 503 属于已配置但不可用，不应误导用户去改配置。
            this.llmAvailable = false
            this.push('assistant', serverError ||
              '抱歉，LLM 服务未配置 API Key，暂时无法回答。请联系管理员配置 DEEPSEEK_API_KEY 或 OPENAI_API_KEY 后重试。')
          } else {
            this.errorMsg = serverError || `AI 服务调用失败（HTTP ${r.status}），请稍后重试`
          }
        }
      } catch (e) {
        this.errorMsg = '无法连接 AI 服务: ' + (e.message || e)
      } finally {
        this.loading = false
        this.$nextTick(() => this.scrollToBottom())
      }
    },
    clearChat() {
      if (!this.messages.length) return
      this.$confirm('确定清空当前对话记录？此操作不可恢复。', '清空对话', {
        confirmButtonText: '确认清空',
        cancelButtonText: '取消',
        type: 'warning'
      }).then(() => {
        this.messages = []
        this.errorMsg = ''
      }).catch(() => {})
    },
    autoGrow() {
      const el = this.$refs.ta
      if (!el) return
      el.style.height = 'auto'
      el.style.height = Math.min(el.scrollHeight, 132) + 'px'
    },
    scrollToBottom() {
      const el = this.$refs.msgBox
      if (el) el.scrollTop = el.scrollHeight
    },
    /* ====== 轻量 Markdown 渲染（先转义再解析，避免 XSS） ====== */
    escapeHtml(s) {
      return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
    },
    inline(s) {
      let t = this.escapeHtml(s)
      t = t.replace(/`([^`]+)`/g, '<code>$1</code>')
      t = t.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      t = t.replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
      return t
    },
    renderMarkdown(text) {
      const lines = String(text || '').split(/\r?\n/)
      let html = ''
      let list = null
      let fence = false
      let codeBuf = []
      const closeList = () => { if (list) { html += `</${list}>`; list = null } }
      for (const raw of lines) {
        const line = raw.trim()
        if (line.startsWith('```')) {
          if (fence) { html += `<pre class="ai-code">${this.escapeHtml(codeBuf.join('\n'))}</pre>`; codeBuf = []; fence = false } else { closeList(); fence = true }
          continue
        }
        if (fence) { codeBuf.push(raw); continue }
        if (!line) { closeList(); continue }
        let m
        if ((m = line.match(/^[-*+]\s+(.*)$/))) {
          if (list !== 'ul') { closeList(); html += '<ul>'; list = 'ul' }
          html += `<li>${this.inline(m[1])}</li>`
          continue
        }
        if ((m = line.match(/^\d+[.)]\s+(.*)$/))) {
          if (list !== 'ol') { closeList(); html += '<ol>'; list = 'ol' }
          html += `<li>${this.inline(m[1])}</li>`
          continue
        }
        if ((m = line.match(/^#{1,6}\s*(.*)$/))) {
          closeList()
          html += `<div class="ai-h">${this.inline(m[1])}</div>`
          continue
        }
        closeList()
        html += `<p>${this.inline(line)}</p>`
      }
      if (fence && codeBuf.length) html += `<pre class="ai-code">${this.escapeHtml(codeBuf.join('\n'))}</pre>`
      closeList()
      return html
    }
  },
  mounted() {
    this.checkLlm()
  }
}
</script>

<style scoped>
.ai-assistant {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 152px);
  min-height: 520px;
  background: var(--bg-card);
  border-radius: var(--border-radius);
  border: 1px solid var(--border-color);
  box-shadow: var(--card-shadow-light);
  overflow: hidden;
}

/* ============ 头部 ============ */
.ai-header {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 20px;
  color: #fff;
  background:
    radial-gradient(120% 160% at 88% -20%, rgba(126,200,227,0.55) 0%, rgba(126,200,227,0) 60%),
    linear-gradient(135deg, #4E9BD1 0%, #3498DB 55%, #2C7BB8 100%);
}
.ai-header::after {
  content: '';
  position: absolute; inset: 0;
  background-image: radial-gradient(rgba(255,255,255,0.16) 1px, transparent 1px);
  background-size: 16px 16px;
  opacity: 0.5;
  pointer-events: none;
}
.ai-head-left { display: flex; align-items: center; gap: 14px; position: relative; z-index: 1; }
.ai-logo {
  position: relative;
  width: 44px; height: 44px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  font-size: 19px; color: #fff;
  border-radius: 14px;
  background: rgba(255,255,255,0.2);
  border: 1px solid rgba(255,255,255,0.35);
  backdrop-filter: blur(4px);
}
.ai-logo-ring {
  position: absolute; inset: -4px;
  border-radius: 18px;
  border: 1.5px solid rgba(255,255,255,0.45);
  opacity: 0;
}
.ai-logo.thinking .ai-logo-ring { opacity: 1; animation: aiRing 1.6s ease-out infinite; }
@keyframes aiRing {
  0% { transform: scale(0.9); opacity: 0.75; }
  100% { transform: scale(1.25); opacity: 0; }
}
.ai-head-text h3 { margin: 0; font-size: 16px; font-weight: 700; letter-spacing: 0.3px; }
.ai-head-text p { margin: 3px 0 0; font-size: 12px; color: rgba(255,255,255,0.82); }

.ai-head-right { display: flex; align-items: center; gap: 10px; position: relative; z-index: 1; }
.ai-status {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: 12px; font-weight: 600;
  padding: 5px 12px; border-radius: var(--radius-pill);
  background: rgba(255,255,255,0.18);
  border: 1px solid rgba(255,255,255,0.28);
  white-space: nowrap;
}
.ai-status.ok { background: rgba(82,183,136,0.34); border-color: rgba(255,255,255,0.4); }
.ai-status.fail { background: rgba(240,160,60,0.38); border-color: rgba(255,255,255,0.4); }
.ai-icon-btn {
  width: 34px; height: 34px;
  display: flex; align-items: center; justify-content: center;
  border-radius: 10px; cursor: pointer;
  background: rgba(255,255,255,0.16);
  border: 1px solid rgba(255,255,255,0.28);
  color: #fff; font-size: 13px;
  transition: var(--transition);
}
.ai-icon-btn:hover:not(:disabled) { background: rgba(255,255,255,0.3); }
.ai-icon-btn:disabled { opacity: 0.4; cursor: not-allowed; }

/* ============ 降级提示 ============ */
.ai-degrade {
  display: flex; align-items: flex-start; gap: 10px;
  padding: 11px 18px; font-size: 12px; line-height: 1.6;
  color: #8a5a20;
  background: var(--state-warn-soft);
  border-bottom: 1px solid rgba(244,162,97,0.3);
}
.ai-degrade > i { margin-top: 2px; color: var(--warning-dark); flex-shrink: 0; }
/* 服务不可达：用偏红配色，与「未配置」明显区分 */
.ai-degrade.is-down {
  color: #8f3b3b;
  background: rgba(224,112,112,0.10);
  border-bottom-color: rgba(224,112,112,0.30);
}
.ai-degrade.is-down > i { color: #C0392B; }
.degrade-body { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
.degrade-body strong { font-size: 12.5px; font-weight: 700; }
.degrade-body span { color: inherit; opacity: 0.88; }
.degrade-retry {
  flex-shrink: 0; margin-top: -2px;
  display: inline-flex; align-items: center; gap: 5px;
  padding: 5px 11px; font-size: 11.5px; font-family: inherit;
  color: inherit; font-weight: 600; cursor: pointer;
  background: rgba(255,255,255,0.7);
  border: 1px solid currentColor; border-radius: var(--radius-pill);
  transition: var(--transition);
}
.degrade-retry:hover { background: #fff; }

/* ============ 消息区 ============ */
.ai-messages {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow-y: auto;
  padding: 22px 20px;
  background:
    radial-gradient(circle at 12% 8%, rgba(91,168,216,0.07), transparent 42%),
    radial-gradient(circle at 88% 92%, rgba(82,183,136,0.06), transparent 40%),
    var(--surface-soft);
  scroll-behavior: smooth;
}
.ai-messages::-webkit-scrollbar { width: 8px; }
.ai-messages::-webkit-scrollbar-thumb { background: rgba(91,168,216,0.28); border-radius: 8px; }
.ai-messages::-webkit-scrollbar-track { background: transparent; }

/* 欢迎区 */
.ai-hero { flex-shrink: 0; margin: auto 0; text-align: center; padding: 18px 6px 28px; }
.hero-badge {
  position: relative;
  width: 66px; height: 66px; margin: 0 auto 16px;
  display: flex; align-items: center; justify-content: center;
  font-size: 26px; color: #fff;
  border-radius: 20px;
  background: linear-gradient(135deg, var(--primary-color), var(--primary-dark));
  box-shadow: 0 12px 28px rgba(91,168,216,0.34);
}
.hero-ring {
  position: absolute; inset: -6px; border-radius: 26px;
  border: 1.5px solid rgba(91,168,216,0.35);
  animation: heroPulse 2.6s ease-in-out infinite;
}
@keyframes heroPulse {
  0%, 100% { transform: scale(1); opacity: 0.7; }
  50% { transform: scale(1.08); opacity: 0.25; }
}
.ai-hero h4 { font-size: 17px; color: var(--text-primary); margin-bottom: 7px; }
.ai-hero > p { font-size: 13px; color: var(--text-muted); max-width: 600px; margin: 0 auto 22px; line-height: 1.7; }
.hero-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; max-width: 640px; margin: 0 auto; text-align: left; }
.hero-card {
  display: flex; align-items: center; gap: 12px;
  padding: 14px 16px;
  background: #fff;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  cursor: pointer; font-family: inherit; text-align: left;
  transition: var(--transition);
}
.hero-card:hover {
  border-color: var(--primary-color);
  box-shadow: var(--card-shadow-hover);
  transform: translateY(-2px);
}
.hc-icon {
  width: 36px; height: 36px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  border-radius: 10px; font-size: 14px;
  color: var(--primary-dark);
  background: rgba(91,168,216,0.1);
}
.hero-card:hover .hc-icon { background: linear-gradient(135deg, var(--primary-color), var(--primary-dark)); color: #fff; }
.hc-text { flex: 1; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.hc-text b { font-size: 13px; color: var(--text-primary); font-weight: 600; }
.hc-text em { font-style: normal; font-size: 11px; color: var(--text-muted); }
.hc-arrow { font-size: 11px; color: var(--text-muted); opacity: 0; transform: translateX(-4px); transition: var(--transition); }
.hero-card:hover .hc-arrow { opacity: 1; transform: translateX(0); color: var(--primary-color); }

/* 气泡 */
.ai-msg { display: flex; align-items: flex-start; gap: 10px; margin-bottom: 18px; flex-shrink: 0; animation: msgIn 0.32s var(--ease-out); }
.ai-msg.user { flex-direction: row-reverse; }
@keyframes msgIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }
.ai-avatar {
  width: 34px; height: 34px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  border-radius: 11px; font-size: 13px; color: #fff;
  background: linear-gradient(135deg, var(--primary-color), var(--primary-dark));
  box-shadow: 0 3px 10px rgba(91,168,216,0.26);
}
.ai-avatar.user { background: linear-gradient(135deg, #6B7C93, #4A5A6E); box-shadow: 0 3px 10px rgba(74,90,110,0.24); }
.ai-body { display: flex; flex-direction: column; gap: 5px; max-width: 76%; min-width: 0; }
.ai-msg.user .ai-body { align-items: flex-end; }
.ai-bubble {
  padding: 11px 15px;
  border-radius: 4px 14px 14px 14px;
  background: #fff;
  border: 1px solid var(--border-color);
  box-shadow: var(--shadow-xs);
  font-size: 14px;
  line-height: 1.72;
  color: var(--text-primary);
  overflow-wrap: break-word;
  word-break: break-word;
}
.ai-bubble.user {
  border-radius: 14px 4px 14px 14px;
  color: #fff;
  border-color: transparent;
  background: linear-gradient(135deg, #4E9BD1, #2C7BB8);
  box-shadow: 0 4px 14px rgba(52,152,219,0.28);
}
.ai-meta { font-size: 11px; color: var(--text-muted); padding: 0 4px; }

/* 思考中 */
.ai-thinking { display: flex; align-items: center; gap: 5px; color: var(--text-muted); }
.ai-thinking .dot {
  width: 7px; height: 7px; border-radius: 50%;
  background: var(--primary-color);
  animation: dotBounce 1.2s infinite ease-in-out;
}
.ai-thinking .dot:nth-child(2) { animation-delay: 0.16s; }
.ai-thinking .dot:nth-child(3) { animation-delay: 0.32s; }
.ai-thinking em { font-style: normal; font-size: 12px; margin-left: 6px; }
@keyframes dotBounce {
  0%, 80%, 100% { transform: translateY(0); opacity: 0.45; }
  40% { transform: translateY(-6px); opacity: 1; }
}

/* ============ 输入区 ============ */
.ai-composer { padding: 14px 20px 16px; background: #fff; border-top: 1px solid var(--surface-line); }
.ai-error {
  display: flex; align-items: center; gap: 8px;
  margin-bottom: 10px; padding: 8px 12px;
  font-size: 12px; color: var(--danger-dark);
  background: var(--state-danger-soft);
  border-radius: var(--radius-sm);
}
.composer-box {
  display: flex; align-items: flex-end; gap: 10px;
  padding: 8px 8px 8px 14px;
  background: var(--surface-soft);
  border: 1.5px solid var(--surface-line);
  border-radius: var(--radius-md);
  transition: var(--transition);
}
.composer-box:focus-within { border-color: var(--primary-color); background: #fff; box-shadow: var(--ring-primary); }
.composer-box textarea {
  flex: 1;
  border: none; outline: none; background: transparent;
  resize: none;
  font-size: 14px; font-family: inherit; line-height: 1.6;
  color: var(--text-primary);
  padding: 6px 0;
  max-height: 132px;
}
.composer-box textarea::placeholder { color: var(--text-muted); }
.send-btn {
  display: inline-flex; align-items: center; gap: 7px;
  padding: 10px 18px;
  border: none; border-radius: var(--radius-sm);
  font-size: 13px; font-weight: 600; font-family: inherit;
  color: #fff; cursor: pointer;
  background: linear-gradient(135deg, var(--primary-color), var(--primary-dark));
  transition: var(--transition);
  flex-shrink: 0;
}
.send-btn:hover:not(:disabled) { box-shadow: 0 5px 16px rgba(91,168,216,0.42); transform: translateY(-1px); }
.send-btn:disabled {
  cursor: not-allowed;
  background: #D3DEE8;
  color: #fff;
  box-shadow: none; transform: none;
}
.composer-hint {
  display: flex; align-items: center; justify-content: space-between;
  margin-top: 8px; padding: 0 4px;
  font-size: 11px; color: var(--text-muted);
}
.composer-hint i { margin-right: 4px; }

@media (max-width: 768px) {
  .ai-assistant { height: auto; min-height: 460px; }
  .ai-messages { max-height: 60vh; }
  .hero-grid { grid-template-columns: 1fr; }
  .ai-body { max-width: 88%; }
  .ai-head-text p { display: none; }
  .composer-hint span:first-child { display: none; }
}
</style>

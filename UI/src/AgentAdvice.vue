<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { CheckCircle2, ChevronRight, Download, RefreshCw, ShieldCheck, Sparkles } from '@lucide/vue'
import { call, scanning, snapshot } from './library'
import Mark from './Mark.vue'
import { sources } from './model'

type Provider = 'codex' | 'claude'
type Connection = {
  id: Provider, command: string, package: string, adapter: string | null, cli: string | null, npm: string | null,
  usesCli: boolean,
}
type Summary = Record<string, Record<string, number>>
type Action = 'agentInstall' | 'agentCheck' | 'agentAsk'
const emit = defineEmits<{ review: [tab: 'files' | 'tasks'] }>()
const adapters = shallowRef<Connection[]>([])
const provider = ref<Provider>('codex')
const active = computed(() => adapters.value.find(a => a.id === provider.value))
const summary = shallowRef<Summary>()
const goal = ref('space')
const job = ref<Action>()
const answer = ref('')
const output = ref<HTMLElement>()
const state = ref('')
const disabled = computed(() => !!job.value || scanning.value)
let alive = true

async function refresh() {
  state.value = ''
  const list = await call<Connection[]>('agentStatus')
  if (list) adapters.value = list
  summary.value = await call<Summary>('adviceSummary', { snapshot: snapshot.value })
}
async function run(action: Action) {
  if (disabled.value || !active.value) return
  job.value = action
  state.value = ''
  answer.value = ''
  const args = { provider: provider.value }
  if (action === 'agentInstall') {
    const list = await call<Connection[]>(action, args)
    if (list) {
      adapters.value = list
      state.value = '已完成安装，可测试 ACP 连接。'
    }
  } else {
    const result = await call<{ text: string }>(action, action === 'agentCheck' ? args :
      { ...args, snapshot: snapshot.value, goal: goal.value, summary: summary.value })
    if (result && alive) {
      if (action === 'agentAsk') {
        answer.value = result.text
        await nextTick(() => output.value?.scrollIntoView({ block: 'nearest' }))
      } else state.value = result.text
    }
  }
  job.value = undefined
}
function cancel() {
  if (job.value) void call('agentCancel')
}
watch(provider, () => { state.value = answer.value = '' })
watch(goal, () => { answer.value = '' })
watch(scanning, value => { if (value) cancel() })
onMounted(refresh)
onBeforeUnmount(() => { alive = false; cancel() })
</script>

<template>
  <section class="advice">
    <div class="section-heading review-heading">
      <h2>本机 Agent<span>ACP</span></h2>
      <button class="link-button" :disabled="disabled" @click="refresh"><RefreshCw :size="14"/>重新检测</button>
    </div>
    <p class="secondary">使用本机适配器和已有登录。Agent 可以给建议，清理仍由你逐项确认。</p>
    <div class="provider-list">
      <button v-for="a in adapters" :key="a.id" :disabled="disabled" class="provider"
        :aria-pressed="provider === a.id" @click="provider = a.id">
        <Mark :kind="a.id"/>
        <span>{{ sources[a.id].label }}<small>{{ a.adapter ? '已找到适配器' : a.cli ? '有 CLI，缺少适配器' : '未找到适配器' }}</small></span>
        <CheckCircle2 v-if="provider === a.id" :size="16"/>
      </button>
    </div>
    <template v-if="active">
      <div v-if="!active.adapter" class="agent-setup">
        <h3>连接 {{ sources[provider].label }}</h3>
        <p class="secondary">需要 {{ active.command }}。确认后安装到 AgentDisk 的支持目录。
          兼容时复用本机 CLI，另行下载 CLI 可能占用数百 MB。</p>
        <button v-if="active.npm" class="pill neutral" :disabled="disabled" @click="run('agentInstall')">
          <Download :size="15"/>安装适配器…
        </button>
        <p v-else class="secondary">请先安装 Node.js 22 或更新版本及 npm，再重新检测。</p>
        <details><summary>手动安装</summary><code class="selectable">npm install -g {{ active.package }}</code></details>
      </div>
      <div v-else class="inline-actions adapter-path">
        <code class="selectable">{{ active.adapter }}{{ active.usesCli ? ' · 复用本机 CLI' : '' }}</code>
        <button class="link-button" :disabled="disabled" @click="run('agentCheck')">测试连接</button>
      </div>
      <p v-if="state" class="secondary" role="status">{{ state }}</p>
      <div class="section-heading review-heading">
        <h3>希望怎样清理？</h3>
        <select v-model="goal" :disabled="disabled" aria-label="分析目标">
          <option value="space">优先腾出空间</option>
          <option value="safe">优先保护数据</option>
          <option value="growth">解释占用差异</option>
        </select>
      </div>
      <details class="advice-numbers" open>
        <summary>将发送的统计摘要</summary>
        <div class="agent-stats">
          <div v-for="(stats, label) in summary" :key="label">
            <strong>{{ label }}</strong>
            <div v-for="(n, key) in stats" :key="key" class="stat-pair"><span>{{ key }}</span><b>{{ n }}</b></div>
          </div>
        </div>
      </details>
      <p class="quiet-note"><ShieldCheck :size="16"/>AgentDisk 只向适配器提供以上汇总和分析要求，不附文件路径、会话 ID 或聊天内容。
        本机 Agent 按自身配置运行，可能联网、消耗额度并留下本地记录。</p>
      <div class="review-buttons">
        <template v-if="job">
          <span role="status">{{ job === 'agentInstall' ? '等待确认或下载中…' : job === 'agentAsk' ? '正在分析占用…' : '正在测试 ACP 连接…' }}</span>
          <button class="pill neutral" @click="cancel">停止</button>
        </template>
        <button v-else class="pill primary" :disabled="disabled || !summary || !active.adapter" @click="run('agentAsk')">
          <Sparkles :size="15"/>发送摘要并分析
        </button>
      </div>
      <article v-if="answer" ref="output" class="agent-answer" aria-live="polite">
        <h3>{{ sources[provider].label }} 的建议</h3>
        <p class="selectable">{{ answer }}</p>
        <div class="inline-actions">
          <button class="link-button" @click="emit('review', 'files')">核对缓存与日志<ChevronRight :size="14"/></button>
          <button class="link-button" @click="emit('review', 'tasks')">展开旧任务<ChevronRight :size="14"/></button>
        </div>
      </article>
    </template>
  </section>
</template>

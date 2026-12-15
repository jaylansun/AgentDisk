<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watchEffect } from 'vue'
import {
  BrushCleaning, ChartPie, ChevronRight, CircleCheck, History, LayoutGrid,
  MessagesSquare, Monitor, Moon, PanelLeft, ScanLine, Search, Settings, ShieldCheck, Sun, X,
} from '@lucide/vue'
import { sessions, size, sourceKeys, sources, total, type Category, type Page, type Scope, type Session } from './model'
import Disk from './Disk.vue'
import Mark from './Mark.vue'
import Overview from './Overview.vue'
import Review from './Review.vue'
import Sessions from './Sessions.vue'
import SheetLens from './SheetLens.vue'
import { listenToMac, reportState, type Material, type MenuOptions } from './native'

const props = defineProps<{ desktop: boolean }>()
const material = ref<Material>()
const menu = ref<MenuOptions>()

const pages = [
  { key: 'overview', label: '空间概览', icon: LayoutGrid },
  { key: 'disk', label: '磁盘分析', icon: ChartPie },
  { key: 'sessions', label: '会话中心', icon: MessagesSquare },
  { key: 'plan', label: '清理计划', icon: BrushCleaning },
  { key: 'history', label: '操作记录', icon: History },
] as const
const themes = [
  { key: 'auto', name: '跟随系统', icon: Monitor },
  { key: 'light', name: '浅色', icon: Sun },
  { key: 'dark', name: '深色', icon: Moon },
] as const
const theme = ref<typeof themes[number]['key']>('auto')
const opaque = ref(false)
const compact = ref(false)
const page = ref<Page>('overview')
const tabIndex = computed(() => pages.findIndex(p => p.key === page.value))
const title = computed(() => pages[tabIndex.value].label)
const scope = ref<Scope>('all')
const selected = ref('')
const category = ref<Category>('agents')
const saved = ref(['w1'])
const candidates = computed(() => sessions.filter(s => s.candidate && !saved.value.includes(s.id)))
const sessionsView = ref<InstanceType<typeof Sessions>>()
const panel = ref<HTMLElement>()
const modal = ref<'search' | 'settings'>()
const sheet = ref<HTMLElement>()
const query = ref('')
const results = computed(() => sessions.filter(s =>
  (s.name + ' ' + sources[s.source].label).toLowerCase().includes(query.value.trim().toLowerCase())))
let previousFocus: HTMLElement | null = null

function openModal(mode: 'settings' | 'search', trigger?: MouseEvent) {
  if (!modal.value) previousFocus = (trigger?.currentTarget ?? document.activeElement) as HTMLElement | null
  modal.value = mode
  query.value = ''
  nextTick(() => sheet.value?.querySelector<HTMLElement>(mode === 'search' ? 'input' : '[aria-pressed=true]')?.focus())
}
function closeModal() {
  modal.value = undefined
  nextTick(() => previousFocus?.focus({ preventScroll: true }))
}
function handleKeys(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'f') {
    event.preventDefault()
    openModal('search')
  }
  if (event.key === 'Escape' && modal.value) closeModal()
  if (event.key === 'Tab' && modal.value) {
    const elements = sheet.value?.querySelectorAll<HTMLElement>('button, input')
    if (!elements?.length) return
    const first = elements[0], last = elements[elements.length - 1]
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
    if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
  }
}
function go(target: Page, source: Scope = 'all') {
  page.value = target
  if (target === 'sessions') {
    scope.value = source
    selected.value = ''
  }
  panel.value?.closest('.workspace')?.scrollTo(0, 0)
  panel.value?.scrollTo(0, 0)
}
function inspectDisk(key: Category) {
  category.value = key
  go('disk')
}
async function showResult(s?: Session) {
  if (!s) return
  closeModal()
  go('sessions', s.source === 'shared' ? 'shared' : 'all')
  await nextTick()
  selected.value = s.id
  sessionsView.value?.fromSearch()
}
function toggleSaved(id: string) {
  saved.value = saved.value.includes(id) ? saved.value.filter(x => x !== id) : [...saved.value, id]
}

const lastScan = ref('今天 09:48')
const log = ref([
  { title: '快速扫描完成', when: lastScan.value, summary: '两个来源 · 跳过 0 项' },
  { title: '已建立扫描基线', when: '12 月 8 日 09:48', summary: 'Codex 和 Claude Code' },
])
const now = () => '今天 ' + new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
const progress = ref(0)
let timer: number | undefined
function scan() {
  if (progress.value) {
    window.clearInterval(timer)
    progress.value = 0
    return
  }
  progress.value = 10
  timer = window.setInterval(() => {
    if (progress.value < 100) { progress.value += 10; return }
    window.clearInterval(timer)
    progress.value = 0
    lastScan.value = now()
    log.value.unshift({ title: '快速扫描演练完成', when: lastScan.value, summary: '两个来源 · 使用示例数据' })
  }, 250)
}
function reviewed(summary: string) {
  log.value.unshift({ title: '清理计划演练完成', when: now(), summary: summary + ' · 未移动文件' })
  go('history')
}
if (props.desktop) {
  const stop = listenToMac(command => {
    if (modal.value) return
    if (command === 'settings' || command === 'search') return openModal(command)
    if (command === 'scan') return scan()
    if (command === 'codex' || command === 'claude') return go('sessions', command)
    const target = pages.find(p => p.key === command)
    if (target) go(target.key)
  }, value => { material.value = value }, options => { menu.value = options })
  onBeforeUnmount(stop)
  const scanning = computed(() => progress.value > 0)
  watchEffect(() => reportState({
    page: page.value, scope: scope.value, count: candidates.value.length,
    scanning: scanning.value, modal: !!modal.value, theme: theme.value, opaque: opaque.value,
  }), { flush: 'post' })
}
onMounted(() => window.addEventListener('keydown', handleKeys))
onBeforeUnmount(() => {
  window.clearInterval(timer)
  window.removeEventListener('keydown', handleKeys)
})
</script>

<template>
  <div class="ad-stage" :class="[{ desktop, opaque }, theme]">
    <div class="ad-window" :class="{ compact }">
      <div class="layout" :inert="!!modal">
        <aside v-if="!desktop" class="side" aria-label="AgentDisk 侧栏">
          <div class="rail-top pywebview-drag-region">
            <div class="lights" aria-hidden="true"><i></i><i></i><i></i></div>
            <button class="sidebar-toggle" :aria-label="compact ? '展开侧栏' : '收起侧栏'"
              :aria-expanded="!compact" @click="compact = !compact"><PanelLeft :size="18"/></button>
          </div>
          <div class="brand"><Mark kind="app"/><strong>AgentDisk</strong></div>
          <nav aria-label="主要功能" :style="{ '--tab': tabIndex }">
            <button v-for="p in pages" :key="p.key" class="rail-link" :aria-label="p.label" :title="p.label"
              :aria-current="page === p.key ? 'page' : undefined" @click="go(p.key)">
              <component :is="p.icon" :size="18"/><span>{{ p.label }}</span>
              <small v-if="p.key === 'plan' && candidates.length">{{ candidates.length }}</small>
            </button>
          </nav>
          <div class="sources-nav">
            <h3>数据来源</h3>
            <button v-for="key in sourceKeys.slice(0, 2)" :key="key" class="rail-link" :title="sources[key].label"
              :aria-label="sources[key].label" :aria-pressed="page === 'sessions' && scope === key"
              @click="go('sessions', key)">
              <Mark :kind="key"/><span>{{ sources[key].label }}</span>
            </button>
          </div>
          <button class="rail-link settings" title="外观设置" aria-label="外观设置" @click="openModal('settings', $event)">
            <Settings :size="18"/><span>外观设置</span>
          </button>
        </aside>
        <main class="workspace">
          <header class="toolbar pywebview-drag-region">
            <h1 class="pywebview-drag-region">{{ title }}</h1>
            <div v-if="!desktop" class="tools">
              <button class="round" aria-label="搜索会话" title="搜索会话 ⌘F" @click="openModal('search', $event)">
                <Search :size="18"/>
              </button>
              <button class="pill primary scan" :class="{ scanning: progress }" :aria-label="progress ? '取消扫描' : '快速扫描'"
                :title="progress ? '取消扫描演练' : '使用示例数据演练快速扫描'" @click="scan">
                <X v-if="progress" :size="16"/><ScanLine v-else :size="17"/>
                <span>{{ progress ? '取消扫描' : '快速扫描' }}</span>
              </button>
            </div>
          </header>
          <div ref="panel" class="content" :key="page">
            <Overview v-if="page === 'overview'" @disk="inspectDisk" @sessions="go('sessions', $event)"/>
            <Disk v-else-if="page === 'disk'" v-model="category" @sessions="go('sessions', $event)"/>
            <Sessions v-else-if="page === 'sessions'" ref="sessionsView" v-model:scope="scope"
              v-model:selected="selected" :saved="saved" @keep="toggleSaved" @review="go('plan')"/>
            <Review v-else-if="page === 'plan'" :candidates="candidates" @reviewed="reviewed"/>
            <section v-else class="log">
              <h2>活动历史</h2>
              <div v-for="(item, i) in log" :key="i" class="file-row">
                <CircleCheck :size="20"/><span>{{ item.title }}<small>{{ item.summary }}</small></span>
                <time>{{ item.when }}</time>
              </div>
              <div class="quiet-note"><ShieldCheck :size="16"/>当前为界面预览，记录只在本次演练中有效。</div>
            </section>
          </div>
          <footer class="status">
            <span v-if="progress" role="status" class="scan-state">
              <progress :value="progress" max="100"></progress>模拟扫描 {{ progress }}%
            </span>
            <span v-else><CircleCheck :size="14"/>上次扫描 {{ lastScan }}<span class="skipped">· 跳过 0 项</span></span>
            <span><ShieldCheck :size="14"/>示例数据</span>
          </footer>
        </main>
      </div>
      <SheetLens v-if="modal && sheet && !opaque && material !== 'solid'" :sheet="sheet"/>
      <div v-if="modal" class="shade" @click.self="closeModal">
        <section ref="sheet" class="sheet" role="dialog" aria-modal="true"
          :aria-label="modal === 'settings' ? '外观设置' : '搜索会话'">
          <div class="section-heading">
            <h2>{{ modal === 'settings' ? '外观设置' : '搜索会话' }}</h2>
            <button class="close" aria-label="关闭" @click="closeModal"><X :size="17"/></button>
          </div>
          <template v-if="modal === 'settings'">
            <div class="theme-options" aria-label="选择外观">
              <button v-for="t in themes" :key="t.key" :aria-pressed="theme === t.key" @click="theme = t.key">
                <component :is="t.icon" :size="18"/>{{ t.name }}
              </button>
            </div>
            <label class="toggle-row">降低透明度<input v-model="opaque" role="switch" type="checkbox"></label>
            <p class="secondary" role="status">
              <template v-if="!desktop">浏览器只预览布局和弹层折射。系统窗口材质仅在 Mac 应用中可用。</template>
              <template v-else-if="material === 'liquid'">侧栏和工具按钮使用 macOS 原生 Liquid Glass。</template>
              <template v-else-if="material === 'vibrancy'">侧栏使用系统毛玻璃，弹层使用局部折射。原生 Liquid Glass 需要 macOS 26 或更高版本。</template>
              <template v-else-if="material === 'solid'">{{ opaque ? '已关闭窗口透光。' : '系统辅助功能已关闭窗口透光。' }}</template>
            </p>
            <div v-if="menu" class="menu-options">
              <label class="toggle-row">在菜单栏显示实时用量
                <input v-model="menu.showMenuBar" role="switch" type="checkbox" @change="reportState({ ...menu })">
              </label>
              <label v-if="menu.showMenuBar" class="toggle-row">关闭窗口后继续运行
                <input v-model="menu.keepRunning" role="switch" type="checkbox" @change="reportState({ ...menu })">
              </label>
              <p class="secondary" role="status">
                <template v-if="menu.showMenuBar">点按屏幕顶部的数字可切换内存、CPU 或磁盘用量。{{ menu.keepRunning ? '按 ⌘Q 退出应用。' : '关闭窗口时退出应用。' }}</template>
                <template v-else>已停止监测。关闭窗口时退出应用。</template>
              </p>
            </div>
          </template>
          <template v-else>
            <label class="search-box">
              <Search :size="17"/>
              <input v-model="query" aria-label="查找名称或来源" type="search" placeholder="查找会话名称或来源"
                @keydown.enter.prevent="showResult(results[0])">
            </label>
            <div class="search-results">
              <button v-for="s in results" :key="s.id" class="file-row" @click="showResult(s)">
                <Mark :kind="s.source"/><span>{{ s.name }}<small>{{ sources[s.source].label }}</small></span>
                <b>{{ size(total(s)) }}</b><ChevronRight :size="14"/>
              </button>
              <p v-if="!results.length" class="secondary" role="status">没找到匹配的会话</p>
            </div>
          </template>
        </section>
      </div>
    </div>
  </div>
</template>

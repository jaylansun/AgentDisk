<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, watchEffect } from 'vue'
import {
  AppWindow, ArrowLeft, ChartPie, ChevronRight, CircleCheck, Folder, History, House,
  MessagesSquare, Monitor, Moon, PanelLeft, ScanLine, Search, Settings, ShieldCheck, Sun, X,
} from '@lucide/vue'
import { defaultSessionOrder, size, sources, when, total, type DiskView, type MoveOutcome, type Page, type Scope, type Session, type Subset } from './model'
import { analyzing, changes, comparing, cancelComparison, connected, diskProgress, diskReport, monitor, moving, notice, progress,
         quick, refreshVolume, report, scan, scanDisk, scanning, start, stopSessionRead, summarizing, usePage, viewingPicture } from './library'
import type { DiskLanding } from './volume'
import AgentAdvice from './AgentAdvice.vue'
import ActivityLog from './ActivityLog.vue'
import CleanupResult from './CleanupResult.vue'
import Applications from './Applications.vue'
import ProjectsView from './ProjectsView.vue'
import Pager from './Pager.vue'
import Disk from './Disk.vue'
import Mark from './Mark.vue'
import Review from './Review.vue'
import SearchField from './SearchField.vue'
import Sessions from './Sessions.vue'
import SessionTime from './SessionTime.vue'
import SheetLens from './SheetLens.vue'
import { listenToMac, reportState, type Material, type MenuOptions } from './native'

const props = defineProps<{ desktop: boolean }>()
const material = ref<Material>()
const menu = ref<MenuOptions>()

const pages = [
  { key: 'plan', label: '首页', icon: House },
  { key: 'projects', label: '项目管理', icon: Folder },
  { key: 'apps', label: '应用管理', icon: AppWindow },
  { key: 'disk', label: '磁盘探索', icon: ChartPie },
] as const
const themes = [
  { key: 'auto', name: '跟随系统', icon: Monitor },
  { key: 'light', name: '浅色', icon: Sun },
  { key: 'dark', name: '深色', icon: Moon },
] as const
const theme = ref<typeof themes[number]['key']>('auto')
const opaque = ref(false)
const solidPreference = window.matchMedia('(prefers-reduced-transparency: reduce), (prefers-contrast: more)')
const solid = ref(solidPreference.matches)
function updateMaterial() { solid.value = solidPreference.matches }
const glass = computed(() => !solid.value && !opaque.value && material.value !== 'solid')
const compact = ref(false)
const page = ref<Page>('plan')
const review = ref<InstanceType<typeof Review>>()
const outcome = ref<MoveOutcome>()
const diskView = ref<DiskView>('folders')
const disk = ref<InstanceType<typeof Disk>>()
const landing = ref<DiskLanding>('usage')
const active = computed(() => page.value === 'history' ? 'plan' : page.value === 'sessions' ? 'projects' : page.value)
const tabIndex = computed(() => pages.findIndex(p => p.key === active.value))
const title = computed(() => page.value === 'history' ? '操作记录' : page.value === 'sessions' ? '会话中心' : pages[tabIndex.value].label)
const projectView = ref<'dev' | 'tasks' | 'jobs'>('dev')
const locationFilter = ref('')
const scope = ref<Scope>('all')
const focus = ref<Pick<Session, 'source' | 'id'>>()
const subset = ref<Subset>()
function viewSessions(source: Scope, group: Subset) {
  go('sessions', source)
  subset.value = group
}
const diskSource = ref('all')
const cleanupCount = computed(() => quick.value?.all?.count ?? 0)
const cleanupSource = ref<Scope>('all')
const panel = ref<HTMLElement>()
const modal = ref<'search' | 'settings'>()
const sheet = ref<HTMLElement>()
const query = ref('')
const { data: results, offset, load, busy } = usePage<Session>('sessions', () =>
  modal.value === 'search' ? { scope: 'search', order: defaultSessionOrder, query: query.value, minimum: 0 } : undefined)
watch(report, () => { focus.value = undefined; locationFilter.value = '' })
let previousFocus: HTMLElement | null = null

function openModal(mode: 'settings' | 'search', trigger?: MouseEvent) {
  if (moving.value || summarizing.value || viewingPicture.value) return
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
    const elements = sheet.value?.querySelectorAll<HTMLElement>('button:enabled, input:enabled, select:enabled, summary')
    if (!elements?.length) return
    const first = elements[0], last = elements[elements.length - 1]
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
    if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
  }
}
function go(target: Page, source: Scope = 'all', view: DiskView = 'folders') {
  if (moving.value || summarizing.value) return
  if (page.value === 'plan' && target === 'plan' && source === 'all') review.value?.navigate('suggestions')
  if (page.value !== target) outcome.value = undefined
  locationFilter.value = ''
  page.value = target
  if (target === 'sessions') {
    scope.value = source
    focus.value = undefined
    subset.value = undefined
  }
  if (target === 'disk') {
    landing.value = 'usage'
    diskView.value = view
    diskSource.value = source
  }
  if (target === 'plan') cleanupSource.value = source
  panel.value?.closest('.workspace')?.scrollTo(0, 0)
  panel.value?.scrollTo(0, 0)
}
function openVolume(target: DiskLanding) {
  go('disk', 'all', 'volume')
  landing.value = target
  if (!diskReport.value && !diskProgress.value) void scanDisk()
}
function openProjects(tab: typeof projectView.value, focus = '') {
  projectView.value = tab
  go('projects')
  locationFilter.value = focus
}
function openApplication(id: string) {
  go('apps')
  locationFilter.value = id
}
function openFrames() {
  go('plan')
  nextTick(() => review.value?.navigate('frames'))
}
function appCaches() {
  go('plan', 'shared')
  nextTick(() => review.value?.openRisk('safe'))
}
function runScan() {
  if (summarizing.value) return stopSessionRead()
  if (comparing.value) return cancelComparison()
  if (page.value === 'disk' && !scanning.value) return scanDisk()
  return scan()
}
function cleaned(result: MoveOutcome) {
  go('plan')
  outcome.value = result
}
function showResult(s?: Session) {
  if (!s || busy.value) return
  closeModal()
  go('sessions', s.source)
  focus.value = { source: s.source, id: s.id }
}
if (props.desktop) {
  const stop = listenToMac(command => {
    if (modal.value || viewingPicture.value || moving.value) return
    if (command === 'settings' || command === 'search') return openModal(command)
    if (command === 'scan') return runScan()
    const target = pages.find(p => p.key === command)
    if (target) go(target.key)
  }, value => { material.value = value }, options => { menu.value = options }, (ticket, grant) => {
    if (!modal.value && !moving.value && page.value === 'plan') review.value?.runSafe(ticket, grant)
  })
  onBeforeUnmount(stop)
  watchEffect(() => reportState({
    page: active.value, quick: page.value === 'plan' ? review.value?.ticket ?? '' : '', count: Math.min(9999, cleanupCount.value),
    scanning: scanning.value || !!comparing.value || !!summarizing.value,
    modal: !!modal.value || viewingPicture.value || moving.value, theme: theme.value, opaque: opaque.value,
  }), { flush: 'post' })
}
let timer: number | undefined
onMounted(() => {
  solidPreference.addEventListener('change', updateMaterial)
  window.addEventListener('keydown', handleKeys)
  if (!connected) return
  void start()
  window.addEventListener('focus', refreshVolume)
  timer = window.setInterval(() => {
    if (page.value === 'plan' || page.value === 'disk') void refreshVolume()
  }, 15000)
})
onBeforeUnmount(() => {
  solidPreference.removeEventListener('change', updateMaterial)
  window.clearInterval(timer)
  window.removeEventListener('focus', refreshVolume)
  window.removeEventListener('keydown', handleKeys)
})
</script>

<template>
  <div class="ad-stage" :class="[{ desktop, opaque }, theme]">
    <div class="ad-window" :class="{ compact }">
      <div class="layout" :inert="!!modal">
        <aside v-if="!desktop" class="side" :class="{ 'glass-side': glass }" aria-label="AgentDisk 侧栏">
          <div class="rail-top pywebview-drag-region">
            <div class="lights" aria-hidden="true"><i></i><i></i><i></i></div>
            <button class="sidebar-toggle" :aria-label="compact ? '展开侧栏' : '收起侧栏'"
              :aria-expanded="!compact" @click="compact = !compact"><PanelLeft :size="18"/></button>
          </div>
          <div class="brand"><Mark kind="app"/><strong>AgentDisk</strong></div>
          <nav aria-label="主要功能" :style="{ '--tab': tabIndex }">
            <button v-for="p in pages" :key="p.key" class="rail-link" :aria-label="p.label" :title="p.label"
              :aria-current="active === p.key ? 'page' : undefined" @click="go(p.key)">
              <component :is="p.icon" :size="18"/><span>{{ p.label }}</span>
              <small v-if="p.key === 'plan' && page !== 'plan' && cleanupCount" title="可一键清理的文件数">{{ cleanupCount > 999 ? '999+' : cleanupCount }}</small>
            </button>
          </nav>
          <button class="rail-link settings" title="设置" aria-label="设置" @click="openModal('settings', $event)">
            <Settings :size="18"/><span>设置</span>
          </button>
        </aside>
        <main class="workspace" :class="{ 'cleaning': page === 'plan' }">
          <header class="toolbar pywebview-drag-region">
            <div class="page-title">
              <h1 class="pywebview-drag-region">{{ title }}</h1>
              <button v-if="page === 'plan'" class="link-button" aria-label="操作记录" title="操作记录" @click="go('history')">
                <History :size="15"/><span>操作记录</span>
              </button>
              <button v-if="page === 'projects'" class="link-button" aria-label="会话中心" title="会话中心" @click="go('sessions')">
                <MessagesSquare :size="15"/><span>会话中心</span>
              </button>
              <button v-if="page === 'history' || page === 'sessions'" class="link-button" :aria-label="'返回' + pages[tabIndex].label" @click="go(active)">
                <ArrowLeft :size="15"/><span>返回{{ pages[tabIndex].label }}</span>
              </button>
            </div>
            <div v-if="!desktop" class="tools">
              <button class="round" aria-label="搜索会话" title="搜索会话 ⌘F" @click="openModal('search', $event)">
                <Search :size="18"/>
              </button>
              <button class="pill primary scan" :class="{ scanning: scanning || !!comparing || !!summarizing }"
                :disabled="!connected || moving" @click="runScan">
                <X v-if="scanning || comparing || summarizing" :size="16"/><ScanLine v-else :size="17"/>
                <span>{{ summarizing ? '停止读取' : comparing ? '停止比对' : scanning ? '取消扫描' : page === 'disk' ? '扫描整盘' : '快速扫描' }}</span>
              </button>
            </div>
          </header>
          <div ref="panel" class="content" :key="page">
            <div v-if="notice && page !== 'plan'" role="alert" class="notice">
              <span>{{ notice }}</span><button aria-label="关闭提示" @click="notice = ''"><X :size="14"/></button>
            </div>
            <div v-if="!connected" class="empty"><Mark kind="app"/>请在 AgentDisk Mac 应用中查看本机数据</div>
            <ActivityLog v-else-if="page === 'history'"/>
            <Review v-else-if="page === 'plan'" ref="review" :source="cleanupSource"
              :glass="glass" @sessions="viewSessions" @volume="openVolume"
              @projects="openProjects" @apps="openApplication"
              @reviewed="cleaned" @disk="(scope, view) => go('disk', scope, view)">
              <div v-if="notice" role="alert" class="notice">
                <span>{{ notice }}</span><button aria-label="关闭提示" @click="notice = ''"><X :size="14"/></button>
              </div>
              <template #outcome>
                <CleanupResult v-if="outcome" :result="outcome" @history="go('history')" @dismiss="outcome = undefined"/>
              </template>
            </Review>
            <Disk v-else-if="page === 'disk'" ref="disk" :key="report?.snapshot" :source="diskSource" :view="diskView"
              :landing="landing" @cleanup="go('plan', $event)" @sessions="go('sessions', $event)"
              @apps="go('apps')" @history="go('history')" @safe="appCaches"/>
            <div v-else-if="!report" class="empty">
              <ScanLine/>{{ progress ? '正在建立本地索引' : '暂无扫描结果' }}
              <button v-if="!progress" class="link-button" @click="scan()">快速扫描</button>
            </div>
            <ProjectsView v-else-if="page === 'projects'" :key="report.snapshot" v-model="projectView" v-model:focus="locationFilter"
              @reviewed="cleaned" @frames="openFrames"/>
            <Sessions v-else-if="page === 'sessions'" :key="report.snapshot + (focus?.id ?? '') + subset" :subset="subset" :obscured="!!modal"
              v-model:scope="scope" :focus="focus" @disk="go('disk', $event)" @cleanup="go('plan', $event)"
              @reviewed="outcome = $event">
              <CleanupResult v-if="outcome" :result="outcome" @history="go('history')" @dismiss="outcome = undefined"/>
            </Sessions>
            <Applications :focus="locationFilter" v-else-if="page === 'apps'" :key="report.snapshot" @reviewed="go('history')"/>
          </div>
          <footer v-if="page !== 'plan'" class="status">
            <span v-if="diskProgress && !progress" role="status" class="scan-state">
              <progress/>整盘扫描 · {{ diskProgress.files.toLocaleString() }} 个文件
            </span>
            <span v-else-if="progress" role="status" class="scan-state">
              <progress></progress>{{ progress.label }} · {{ progress.files.toLocaleString() }} 个文件
            </span>
            <span v-else-if="moving" role="status">正在核对清理结果</span>
            <span v-else-if="page === 'disk' && disk?.whole && diskReport">
              <CircleCheck :size="14"/>整盘扫描 {{ when(diskReport.when) }} · {{ diskReport.files.toLocaleString() }} 个文件
            </span>
            <span v-else-if="report"><CircleCheck :size="14"/>上次扫描 {{ when(report.when, true) }}
              <button v-if="total(report.skips)" class="link-button" @click="go('disk', 'shared')">跳过 {{ total(report.skips) }} 项</button>
            </span>
            <span v-else>{{ connected ? '等待扫描' : '未连接本地数据' }}</span>
            <span v-if="analyzing" role="status"><progress></progress>正在分析清理项</span>
            <span v-else><ShieldCheck :size="14"/>本机扫描</span>
          </footer>
        </main>
      </div>
      <SheetLens v-if="modal && sheet && glass" :sheet="sheet"/>
      <div v-if="modal" class="shade" @click.self="closeModal">
        <section ref="sheet" class="sheet" :class="{ 'settings-sheet': modal === 'settings' }" role="dialog" aria-modal="true"
          :aria-label="modal === 'settings' ? '设置' : '搜索会话'">
          <div class="section-heading">
            <h2>{{ modal === 'settings' ? '设置' : '搜索会话' }}</h2>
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
              <template v-else-if="material === 'liquid'">侧栏选中项和工具按钮使用 macOS 原生 Liquid Glass。</template>
              <template v-else-if="material === 'vibrancy'">侧栏实时模糊窗口背后的内容，选中项随页面切换。原生 Liquid Glass 需要 macOS 26 或更高版本。</template>
              <template v-else-if="material === 'solid'">{{ opaque ? '已关闭窗口透光。' : '系统辅助功能已关闭窗口透光。' }}</template>
            </p>
            <template v-if="connected">
              <label class="toggle-row">跟踪空间变化
                <input type="checkbox" :checked="changes?.enabled" @change="monitor(($event.target as HTMLInputElement).checked)">
              </label>
              <p class="secondary">{{ changes?.unavailable ? '系统监听暂不可用，仍可手动扫描。' :
                '仅在应用运行时监听常用目录。变化后按需统计大小，不读正文。关闭后仍可比较扫描结果。' }}</p>
              <AgentAdvice/>
            </template>
            <div v-if="menu" class="menu-options">
              <label class="toggle-row">在菜单栏显示实时用量
                <input v-model="menu.showMenuBar" role="switch" type="checkbox" @change="reportState({ ...menu })">
              </label>
              <label v-if="menu.showMenuBar" class="toggle-row">关闭窗口后继续运行
                <input v-model="menu.keepRunning" role="switch" type="checkbox" @change="reportState({ ...menu })">
              </label>
              <p class="secondary" role="status">
                <template v-if="menu.showMenuBar">点按顶部图表可切换指标或隐藏数字。{{ menu.keepRunning ? '按 ⌘Q 退出。' : '关闭窗口时退出。' }}</template>
                <template v-else>已停止监测。关闭窗口时退出应用。</template>
              </p>
            </div>
          </template>
          <template v-else>
            <SearchField v-model="query" label="查找名称或来源" placeholder="查找标题、概述、别名、ID 或来源"
              @submit="showResult(results.rows[0])"/>
            <div class="search-results">
              <button v-for="s in results.rows" :key="s.id" class="file-row" @click="showResult(s)">
                <Mark :kind="s.source"/><span class="truncate" :title="s.name">{{ s.name }}<small class="truncate">
                  {{ sources[s.source].label }} · <SessionTime :session="s"/>
                </small></span>
                <b>{{ size(s.amount) }}</b><ChevronRight :size="14"/>
              </button>
              <Pager :offset="offset" :length="results.rows.length" :more="results.more" @load="load"/>
              <p v-if="!results.rows.length" class="secondary" role="status">
                {{ !report ? '完成扫描后可搜索' : busy ? '正在搜索' : '没找到匹配的会话' }}
              </p>
            </div>
          </template>
        </section>
      </div>
    </div>
  </div>
</template>

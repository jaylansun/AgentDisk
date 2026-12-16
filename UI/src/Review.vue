<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { GlassTabs } from '@thegw/liquidglass-vue'
import type { Suggestion } from './insights'
import Suggestions from './Suggestions.vue'
import SpaceUsage from './SpaceUsage.vue'
import TaskTimeline from './TaskTimeline.vue'
import MediaReview from './MediaReview.vue'
import { ChevronDown, ChevronRight, CircleCheck, FolderSearch, ScanLine, Sparkles, Trash2 } from '@lucide/vue'
import {
  size, sources, total, when, type Candidate, type CleanupSource, type DiskView, type MoveOutcome,
  type ComparedFile, type OldTask, type Purpose, type Subset, type RiskLevel, type Scope, type WorkSelection,
} from './model'
import {
  analysis, analyze, analyzing, call, cleaning, cleanSafe, comparing, eligible, finishMove, moving, notice, preparing, progress,
  quick, report, reveal, scan, scanning, snapshot, stopAnalysis, usePage,
} from './library'
import { risk, riskOrder } from './risk'
import RiskFiles from './RiskFiles.vue'
import Mark from './Mark.vue'
import OldTasks from './OldTasks.vue'
import Overview from './Overview.vue'

const props = defineProps<{ source: Scope, glass: boolean }>()
const emit = defineEmits<{ reviewed: [result: MoveOutcome], sessions: [scope: Scope, subset: Subset], disk: [scope: Scope, view?: DiskView] }>()
const tabs = [
  { value: 'suggestions', label: '清理建议' },
  { value: 'usage', label: '空间去向' },
  { value: 'risk', label: '风险分级' },
]
const view = ref('suggestions')
const tab = computed(() => view.value === 'media' ? 'suggestions' : view.value === 'timeline' ? 'usage' : view.value)
const category = ref<Purpose>()
const media = ref<InstanceType<typeof MediaReview>>()
const copies = ref<ComparedFile[]>([])
const home = ref<HTMLElement>()
const insights = computed(() => eligible.value.insights)
const origin = (value: Scope): CleanupSource => value === 'codex' || value === 'claude' ? value : 'all'
const source = ref(origin(props.source))
const filtered = computed(() => source.value !== 'all')
const expanded = ref(new Set<RiskLevel>())
const cacheRows = ref<Candidate[]>([])
const logRows = ref<Candidate[]>([])
const work = ref<WorkSelection[]>([])
const files = computed(() => [...cacheRows.value, ...logRows.value])
const selection = computed(() => [...copies.value, ...files.value, ...work.value.flatMap(group => group.rows)])
const amount = computed(() => selection.value.reduce((sum, item) => sum + item.amount, 0))
const remaining = computed(() => 50 - selection.value.length)
const disabled = computed(() => moving.value || scanning.value || !!comparing.value)
const levels = computed(() => eligible.value.levels?.[source.value])
const retained = computed(() => eligible.value.retained?.filter(row => !filtered.value || row.source === source.value))
const offer = computed(() => quick.value?.[source.value])
const safe = computed(() => levels.value?.safe ?? offer.value ?? (quick.value ? { count: 0, amount: 0 } : undefined))
const ticket = computed(() => {
  if (moving.value || view.value === 'media' || selection.value.length || (report.value && scanning.value)) return ''
  return offer.value?.token ?? ''
})
const { data: tasks, offset: taskOffset, busy: loadingTasks, load: loadTasks } = usePage<OldTask>('tasks',
  () => expanded.value.has('danger') ? {} : undefined)
const provider = computed(() => analysis.value.provider && sources[analysis.value.provider].label)
const agentResult = computed(() => analysis.value.status === 'done')
const headline = computed(() => {
  if (agentResult.value) return provider.value + ' 已分析'
  if (analyzing.value) return '正在分析'
  if (analysis.value.status === 'stopped') return '已停止分析'
  if (analysis.value.status === 'error') return (provider.value ?? 'Agent') + ' 分析未完成'
  return '本机分级'
})
const advice = computed(() => {
  if (agentResult.value) return analysis.value.reason
  if (analyzing.value) return '可以直接清理安全项，无需等待。'
  if (analysis.value.status === 'error') return (analysis.value.error ?? '暂不可用') + '。仍可使用本机清单。'
  return '按文件用途判断风险，清理前会跳过占用或已变化的文件。'
})

function navigate(target: string, item?: Purpose) {
  if (disabled.value || selection.value.length) return
  category.value = item
  view.value = target
  expanded.value.clear()
  home.value?.closest('.workspace')?.scrollTo(0, 0)
  home.value?.closest('.content')?.scrollTo(0, 0)
}
function switchTab(value: string | null) {
  if (value && tabs.some(t => t.value === value)) navigate(value)
}
function openRisk(level: RiskLevel) {
  if (disabled.value || selection.value.length) return
  navigate('risk')
  if (levels.value?.[level].count) expanded.value.add(level)
  nextTick(() => home.value?.querySelector<HTMLElement>('.tier-' + level)?.scrollIntoView({ block: 'start' }))
}
function openSuggestion(item: Suggestion) {
  if (disabled.value || selection.value.length) return
  if (item.level) return openRisk(item.level)
  if (item.action === 'sessions' && item.source) return emit('sessions', item.source, item.subset ?? '')
  if (item.action === 'category') return navigate('usage', item.category)
  if (item.action === 'timeline' || item.action === 'media') navigate(item.action)
}
function clear() {
  copies.value = []
  cacheRows.value = []
  logRows.value = []
  work.value = []
}
function toggle(level: RiskLevel) {
  if (disabled.value) return
  if (!expanded.value.delete(level)) expanded.value.add(level)
}
watch(() => props.source, value => { source.value = origin(value) })
watch([source, scanning, snapshot], () => {
  clear()
  expanded.value.clear()
  category.value = undefined
  if (view.value === 'timeline' || view.value === 'media') view.value = 'suggestions'
})
function runSafe(token: string, grant: string) {
  if (token && token === ticket.value) void cleanSafe(token, grant, result => emit('reviewed', result))
}
defineExpose({ ticket, runSafe })

async function submit() {
  if (!selection.value.length || disabled.value || remaining.value < 0) return
  moving.value = true
  notice.value = ''
  const plan = copies.value.length
    ? await call<{ token: string }>('previewTargets', {
      snapshot: snapshot.value, inspection: media.value?.token, ids: copies.value.map(row => row.target),
    })
    : await call<{ token: string }>('preview', {
    snapshot: snapshot.value, source: source.value, ids: files.value.map(row => row.id),
    work: work.value.map(group => ({ inspection: group.inspection, ids: group.rows.map(row => row.id) })),
  })
  if (!plan) { moving.value = false; return }
  await finishMove(plan.token, result => emit('reviewed', result))
}
</script>

<template>
  <section ref="home" class="review-view checklist cleanup-plan">
    <Overview :glass="glass" :safe="safe" :enabled="!!ticket" @disk="emit('disk', $event)" @clean="runSafe(ticket, '')"/>
    <slot/>
    <div v-if="!report && !cleaning" class="empty startup">
      <p v-if="preparing" role="status">正在检查可重建缓存…</p>
      <template v-else-if="progress">
        <progress aria-label="扫描进度"/>
        <p>正在分析其他数据 · {{ progress.files.toLocaleString() }} 个文件</p>
        <p class="secondary">{{ progress.label }} · {{ size(progress.bytes) }}</p>
      </template>
      <button v-else class="pill neutral" @click="scan()"><ScanLine :size="16"/>扫描本机 Agent 目录</button>
    </div>
    <template v-if="report && levels">
      <div class="section-heading review-heading">
        <div :inert="disabled || !!selection.length" class="view-switch">
          <GlassTabs v-if="glass" class="plan-tabs" :model-value="tab" :options="tabs" label="清理视图"
            highlight-class-name="tab-highlight" @update:model-value="switchTab"/>
          <div v-else class="plan-tabs plain-tabs" role="group" aria-label="清理视图">
            <button v-for="t in tabs" :key="t.value" :aria-pressed="tab === t.value"
              @click="switchTab(t.value)">{{ t.label }}</button>
          </div>
        </div>
        <span class="source-total" v-if="view === 'suggestions'">
          已扫描 <b>{{ size(source === 'all' ? total(report.sizes) : report.sizes[source]) }}</b>
        </span>
        <label class="select-glass">
          <select v-model="source" aria-label="清理来源" :disabled="disabled">
            <option value="all">全部来源</option><option value="codex">Codex</option><option value="claude">Claude Code</option>
          </select>
          <ChevronDown :size="13"/>
        </label>
      </div>
      <div v-if="!filtered && !scanning && analysis.status !== 'local' && !moving && (view === 'suggestions' || view === 'risk')"
        class="analysis-line" role="status" :class="{ done: agentResult }">
        <Mark v-if="agentResult && analysis.provider" :kind="analysis.provider"/>
        <Sparkles v-else :size="16"/>
        <div><strong>{{ headline }}</strong><span class="selectable">{{ advice }}</span></div>
        <button v-if="analyzing" class="link-button" @click="stopAnalysis">停止</button>
        <button v-else-if="analysis.status === 'available'" class="link-button ask-analysis" :disabled="disabled"
          @click="analyze(true)">用 {{ provider }} 分析…</button>
      </div>
      <template v-if="insights">
        <Suggestions v-if="view === 'suggestions'" :glass="glass" :key="source" :data="insights" :source="source" :disabled="disabled"
          :logs="levels.caution" @open="openSuggestion"/>
        <SpaceUsage v-else-if="view === 'usage'" :key="source + (category?.family ?? '')" :source="source"
          :rows="insights.breakdown" :start="category" @tasks="navigate('timeline')"
          @sessions="(key, group) => emit('sessions', key, group)"/>
        <TaskTimeline v-else-if="view === 'timeline'" @back="navigate('usage')" @review="openRisk('danger')"/>
        <MediaReview v-else-if="view === 'media'" ref="media" v-model="copies" :summary="insights.media" :pairs="insights.pairs"
          @back="navigate('suggestions')"/>
      </template>
      <div v-show="view === 'risk'" class="risk-list" aria-label="风险分级">
        <section v-for="level in riskOrder" :key="level" class="risk-section" :class="'tier-' + level">
          <button class="risk-header" :data-level="level" :disabled="disabled || !levels[level].count"
            :aria-expanded="expanded.has(level)" :aria-label="risk[level].title + ' · ' + risk[level].name"
            @click="toggle(level)">
            <span class="risk-icon" :class="'risk-' + level"><component :is="risk[level].icon" :size="20"/></span>
            <span class="risk-copy">
              <span class="risk-title">{{ risk[level].name }}<span class="risk-label" :class="'risk-' + level">{{ risk[level].title }}</span></span>
              <small>{{ risk[level].note }}</small>
            </span>
            <span class="risk-size"><b>{{ size(levels[level].amount) }}</b>
              <small>{{ levels[level].count.toLocaleString() }} 个文件</small>
            </span>
            <ChevronRight :size="15" class="disclosure"/>
          </button>
          <div v-if="expanded.has(level)" class="risk-detail">
            <RiskFiles v-if="level === 'safe'" v-model="cacheRows" :source="source" :level="level"
              :remaining="remaining" :disabled="disabled"/>
            <RiskFiles v-else-if="level === 'caution'" v-model="logRows" :source="source" :level="level"
              :remaining="remaining" :disabled="disabled"/>
            <OldTasks v-else-if="level === 'danger'" v-model="work" :data="tasks" :offset="taskOffset"
              :busy="loadingTasks" :at-limit="remaining <= 0" @load="loadTasks"/>
            <template v-else>
              <p class="secondary">仅统计下列位置中受保护的文件。自选目录和用途不明的文件始终保留。</p>
              <div v-for="entry in retained" :key="entry.key" class="retained-row">
                <Mark :kind="entry.source"/>
                <span>{{ entry.name }}<small class="selectable" :title="entry.path">
                  {{ entry.count.toLocaleString() }} 个文件 · {{ entry.path }}
                </small></span>
                <b>{{ size(entry.amount) }}</b>
                <button class="finder" :aria-label="'在 Finder 中查看 ' + entry.name" @click="reveal(entry.id)">
                  <FolderSearch :size="16"/>
                </button>
              </div>
            </template>
          </div>
        </section>
      </div>
      <div class="review-buttons">
        <span v-if="progress" class="scan-state" role="status"><progress/>{{ progress.label }} · {{ progress.files.toLocaleString() }} 个文件</span>
        <span v-else-if="cleaning" role="status">正在核对文件，跳过占用或已变化的项目…</span>
        <span v-else-if="moving" role="status">正在核对所选项目…</span>
        <template v-else-if="selection.length">
          <span aria-live="polite">已选 {{ selection.length }} 项 · <b>{{ size(amount) }}</b>{{ remaining <= 0 ? '（已达上限）' : '' }}</span>
          <button class="link-button" :disabled="disabled" @click="clear">清空选择</button>
          <button class="pill primary" :disabled="disabled || remaining < 0" @click="submit">
            <Trash2 :size="15"/>移入废纸篓…
          </button>
        </template>
        <template v-else>
          <span class="scan-summary">
            <CircleCheck :size="14"/>{{ report.complete ? '扫描于' : '部分未读' }} {{ when(report.when) }}
            <button v-if="total(report.skips)" class="link-button" @click="emit('disk', 'all')">跳过 {{ total(report.skips) }} 项</button>
          </span>
          <button class="link-button" :disabled="disabled" @click="emit('disk', source, 'largest')">查看大文件<ChevronRight :size="14"/></button>
        </template>
      </div>
    </template>
  </section>
</template>

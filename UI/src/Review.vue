<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  CheckCheck, ChevronDown, ChevronRight, CircleCheck, FolderSearch, ShieldCheck, Sparkles, Trash2,
} from '@lucide/vue'
import {
  size, sources, total, when, type Candidate, type CleanupSource, type DiskView, type MoveOutcome,
  type OldTask, type Scope, type WorkSelection,
} from './model'
import {
  analysis, analyze, analyzing, call, eligible, finishMove, moving, notice, progress, report, scanning,
  snapshot, stopAnalysis, usePage,
} from './library'
import FileGroups from './FileGroups.vue'
import Mark from './Mark.vue'
import OldTasks from './OldTasks.vue'
import Overview from './Overview.vue'
import Pager from './Pager.vue'

const props = defineProps<{ source: Scope }>()
const emit = defineEmits<{ reviewed: [result: MoveOutcome], disk: [scope: Scope, view?: DiskView], apps: [] }>()
const origin = (value: Scope): CleanupSource => value === 'codex' || value === 'claude' ? value : 'all'
const source = ref(origin(props.source))
const filtered = computed(() => source.value !== 'all')
const { data, offset, busy, load } = usePage<Candidate>('candidates', () => ({ source: source.value }))
const { data: tasks, offset: taskOffset, busy: loadingTasks, load: loadTasks } = usePage<OldTask>('tasks',
  () => source.value === 'claude' ? undefined : {})
const taskList = ref<InstanceType<typeof OldTasks>>()
const checked = ref<string[]>([])
const work = ref<WorkSelection[]>([])
const selection = computed(() => [...data.value.rows.filter(row => checked.value.includes(row.id)),
  ...work.value.flatMap(group => group.rows)])
const amount = computed(() => selection.value.reduce((sum, item) => sum + item.amount, 0))
const remaining = computed(() => 50 - selection.value.length)
const loading = computed(() => busy.value || loadingTasks.value)
const disabled = computed(() => moving.value || scanning.value || loading.value)
const combined = computed(() => (data.value.amount ?? 0) + (tasks.value.amount ?? 0))
const paginated = computed(() => !!offset.value || data.value.more)
const suggested = computed(() => data.value.rows.filter(row => row.rebuildable))
const optional = computed(() => data.value.rows.filter(row => !row.rebuildable))
const optionalCount = computed(() => (data.value.count ?? 0) - (data.value.suggestedCount ?? 0))
const optionalBytes = computed(() => (data.value.amount ?? 0) - (data.value.suggestedAmount ?? 0))
const provider = computed(() => analysis.value.provider && sources[analysis.value.provider].label)
const agentResult = computed(() => analysis.value.status === 'done' && !filtered.value)
const headline = computed(() => {
  if (agentResult.value) return provider.value + ' 已分析'
  if (analyzing.value) return '正在分析'
  if (analysis.value.status === 'stopped') return '已停止分析'
  if (analysis.value.status === 'error') return (provider.value ?? 'Agent') + ' 分析未完成'
  return '本机清单'
})
const advice = computed(() => {
  if (agentResult.value) return analysis.value.reason
  if (analyzing.value) return '可以先选择清理项，无需等待。'
  if (analysis.value.status === 'error') return (analysis.value.error ?? '暂不可用') + '。仍可使用本机清单。'
  if (suggested.value.length) return '优先清理可重建的缓存。会话、配置和交付物会保留。'
  if (tasks.value.reviewable) return '工作目录可能有唯一的源码或素材，请先确认已备份。'
  return '只找到历史日志，仍在排查问题时建议保留。'
})

function clear() {
  checked.value = []
  work.value = []
}
watch(() => props.source, value => { source.value = origin(value) })
watch([source, scanning], clear)
function page(start: number) {
  if (disabled.value) return
  checked.value = []
  void load(start)
}
function selectSuggested() {
  if (disabled.value || selection.value.length || suggested.value.length > remaining.value) return
  checked.value = suggested.value.map(row => row.id)
}
async function submit() {
  if (!selection.value.length || disabled.value || remaining.value < 0) return
  moving.value = true
  notice.value = ''
  const plan = await call<{ token: string }>('preview', {
    snapshot: snapshot.value, source: source.value, ids: checked.value,
    work: work.value.map(group => ({ inspection: group.inspection, ids: group.rows.map(row => row.id) })),
  })
  if (!plan) { moving.value = false; return }
  await finishMove(plan.token, result => emit('reviewed', result))
}
</script>

<template>
  <section class="review-view checklist cleanup-plan">
    <Overview :amount="loading ? undefined : combined" :suggested="data.suggestedAmount" @disk="emit('disk', $event)">
      <label v-if="eligible.count || eligible.taskCount || filtered" class="select-glass">
        <select v-model="source" aria-label="清理来源" :disabled="disabled">
          <option value="all">全部来源</option><option value="codex">Codex</option><option value="claude">Claude Code</option>
        </select>
        <ChevronDown :size="13"/>
      </label>
    </Overview>
    <div v-if="combined && !scanning" class="analysis-line" role="status" :class="{ done: agentResult }">
      <Mark v-if="agentResult && analysis.provider" :kind="analysis.provider"/>
      <Sparkles v-else-if="analyzing" :size="18"/>
      <CircleCheck v-else :size="18"/>
      <div><strong>{{ headline }}</strong><span class="selectable">{{ advice }}</span></div>
      <button v-if="analyzing" class="link-button" @click="stopAnalysis">停止</button>
      <button v-else-if="analysis.status === 'available' && !filtered" class="link-button ask-analysis" :disabled="disabled"
        @click="analyze(true)">用 {{ provider }} 分析…</button>
    </div>
    <section v-if="data.rows.length" class="cleanup-files" aria-label="缓存与日志">
      <p v-if="paginated" class="secondary">本页 {{ data.rows.length }} 项，翻页后清除本页的文件选择。</p>
      <section v-if="suggested.length" class="suggested-files">
        <div class="section-heading review-heading">
          <h2>建议清理<span>{{ data.suggestedCount }} 项 · {{ size(data.suggestedAmount) }}</span></h2>
        </div>
        <FileGroups :key="source + offset" v-model="checked" :items="suggested" :disabled="disabled" :remaining="remaining"/>
      </section>
      <section v-if="optional.length" class="optional-files">
        <div class="section-heading review-heading">
          <h2>按需清理<span>{{ optionalCount }} 项 · {{ size(optionalBytes) }}</span></h2>
        </div>
        <FileGroups :key="source + offset" v-model="checked" :items="optional" :disabled="disabled" :remaining="remaining"/>
      </section>
      <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="page"/>
    </section>
    <div v-if="!combined && !loading && !scanning" class="empty clean-state">
      <ShieldCheck/>
      <h2>{{ filtered ? '当前筛选下没有清理项' : '没有符合清理条件的文件' }}</h2>
      <p>会话记录、配置和交付物均已保留。</p>
      <button v-if="filtered" class="pill neutral" @click="source = 'all'">查看全部来源</button>
      <div v-else class="inline-actions">
        <button class="pill neutral" @click="emit('disk', 'all', 'largest')">查看大文件</button>
        <button class="link-button" @click="emit('apps')">卸载应用<ChevronRight :size="14"/></button>
      </div>
    </div>
    <OldTasks v-if="source !== 'claude'" ref="taskList" :key="source" v-model="work" :data="tasks"
      :offset="taskOffset" :busy="loadingTasks" :at-limit="remaining <= 0" @load="loadTasks"/>
    <div class="review-buttons">
      <span v-if="progress" class="scan-state" role="status"><progress/>{{ progress.label }} · {{ progress.files.toLocaleString() }} 个文件</span>
      <span v-else-if="moving" role="status">正在核对所选项目…</span>
      <template v-else-if="selection.length">
        <span aria-live="polite">已选 {{ selection.length }} 项 · <b>{{ size(amount) }}</b>{{ remaining <= 0 ? '（已达上限）' : '' }}</span>
        <button class="link-button" :disabled="disabled" @click="clear">清空选择</button>
        <button class="pill primary" :disabled="disabled || remaining < 0" @click="submit">
          <Trash2 :size="15"/>移入废纸篓…
        </button>
      </template>
      <template v-else>
        <span v-if="report" class="scan-summary">
          <CircleCheck :size="14"/>扫描于 {{ when(report.when) }}
          <button v-if="total(report.skips)" class="link-button" @click="emit('disk', 'all')">跳过 {{ total(report.skips) }} 项</button>
        </span>
        <button v-if="suggested.length" class="pill primary select-files" :disabled="disabled" @click="selectSuggested">
          <CheckCheck :size="16"/>选中{{ paginated ? '本页' : '' }}建议项
        </button>
        <button v-else-if="taskList?.canInspect" class="pill primary inspect-largest" :disabled="disabled"
          @click="taskList?.inspectLargest()"><FolderSearch :size="16"/>核对{{ taskOffset ? '本页' : '' }}最大任务</button>
      </template>
    </div>
  </section>
</template>

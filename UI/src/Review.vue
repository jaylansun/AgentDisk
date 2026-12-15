<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronRight, CircleCheck, ShieldCheck, Sparkles, Trash2 } from '@lucide/vue'
import { size, sources, type Candidate, type CleanupSource, type Scope, type WorkSelection } from './model'
import { analysis, analyzing, call, eligible, finishMove, moving, notice, scanning, snapshot, stopAnalysis, usePage } from './library'
import Mark from './Mark.vue'
import OldTasks from './OldTasks.vue'
import Pager from './Pager.vue'
import SelectionRows from './SelectionRows.vue'

const props = defineProps<{ source: Scope }>()
const emit = defineEmits<{ reviewed: [] }>()
const origin = (value: Scope): CleanupSource => value === 'codex' || value === 'claude' ? value : 'all'
const source = ref(origin(props.source))
const defaultDays = () => eligible.value.ranges?.[source.value]?.days ?? 30
const days = ref(defaultDays())
const { data, offset, busy, load } = usePage<Candidate>('candidates', () => ({ days: days.value, source: source.value }))
const checked = ref<string[]>([])
const work = ref<WorkSelection[]>([])
const expanded = ref<string[]>([])
const selection = computed(() => [...data.value.rows.filter(row => checked.value.includes(row.id)),
  ...work.value.flatMap(group => group.rows)])
const amount = computed(() => selection.value.reduce((sum, item) => sum + item.amount, 0))
const remaining = computed(() => 50 - selection.value.length)
const disabled = computed(() => moving.value || scanning.value || busy.value)
const taskTotals = ref({ days: 7, count: eligible.value.taskCount ?? 0, amount: eligible.value.tasks ?? 0 })
const provider = computed(() => analysis.value.provider && sources[analysis.value.provider].label)
const agentResult = computed(() => analysis.value.status === 'done' && source.value === 'all'
  && days.value === defaultDays() && taskTotals.value.days === 7)
const priority = computed(() => {
  if (agentResult.value) return analysis.value.focus
  const tasks = source.value !== 'claude' && taskTotals.value.count
  if (tasks && taskTotals.value.amount > (data.value.amount ?? 0)) return 'tasks'
  if (data.value.count) return 'files'
})
const headline = computed(() => {
  if (agentResult.value) return provider.value + ' 已分析'
  if (analyzing.value) return '正在分析'
  if (analysis.value.status === 'stopped') return '本机清单 · 已停止 Agent 分析'
  if (analysis.value.status === 'error') return '本机清单 · ' + (provider.value ?? 'Agent') + ' ' + (analysis.value.error ?? '暂不可用')
  return '本机清单'
})
const advice = computed(() => {
  if (agentResult.value) return analysis.value.reason
  if (busy.value) return '正在整理清单…'
  if (priority.value === 'tasks') {
    return '旧任务有 ' + size(taskTotals.value.amount) + ' 待核对。先检查最大的工作目录，确认源码和素材已有备份。'
  }
  if (priority.value === 'files') {
    const hasCache = data.value.rows.some(row => row.name.includes('缓存'))
    return hasCache ? '可以先核对可重建的缓存。日志可能仍有排障价值。' : '可先核对历史日志，保留仍用于排障的文件。'
  }
  return '当前范围没有符合条件的清理项。会话和配置始终保留。'
})
const groups = computed(() => {
  const result = new Map<string, Candidate[]>()
  for (const item of data.value.rows) {
    const list = result.get(item.name) ?? []
    list.push(item)
    result.set(item.name, list)
  }
  return [...result.entries()].map(([name, rows]) => ({
    name, rows, source: rows[0].source!, impact: rows[0].impact,
    selected: rows.filter(row => checked.value.includes(row.id)).length,
    amount: rows.reduce((sum, row) => sum + row.amount, 0),
  })).sort((a, b) => b.amount - a.amount)
})
function toggleGroup(rows: Candidate[], selected: number) {
  const ids = rows.map(row => row.id)
  if (disabled.value) return
  const others = checked.value.filter(id => !ids.includes(id))
  if (selected === rows.length || rows.length - selected > remaining.value) checked.value = others
  else checked.value = [...others, ...ids]
}
function toggle(name: string) {
  expanded.value = expanded.value.includes(name) ? expanded.value.filter(n => n !== name) : [...expanded.value, name]
}
function clearFiles() {
  checked.value = []
  expanded.value = []
}
function clear() {
  checked.value = []
  work.value = []
}
watch(() => props.source, value => { source.value = origin(value) })
watch(source, () => {
  days.value = defaultDays()
  work.value = []
  taskTotals.value = { days: 7, count: eligible.value.taskCount ?? 0, amount: eligible.value.tasks ?? 0 }
  clearFiles()
}, { flush: 'sync' })
watch([days, scanning], clearFiles)
async function page(start: number) {
  if (disabled.value) return
  clearFiles()
  await load(start)
}
async function submit() {
  if (!selection.value.length || disabled.value || remaining.value < 0) return
  moving.value = true
  notice.value = ''
  const plan = await call<{ token: string }>('preview', {
    snapshot: snapshot.value, source: source.value, days: days.value, ids: checked.value,
    work: work.value.map(group => ({ inspection: group.inspection, ids: group.rows.map(row => row.id) })),
  })
  if (!plan) { moving.value = false; return }
  await finishMove(plan.token, () => emit('reviewed'))
}
</script>

<template>
  <section class="review-view checklist cleanup-plan">
    <div class="analysis-line" role="status" :class="{ done: agentResult }">
      <Mark v-if="agentResult && analysis.provider" :kind="analysis.provider"/>
      <Sparkles v-else-if="analyzing" :size="19"/>
      <CircleCheck v-else :size="19"/>
      <div>
        <strong>{{ headline }}</strong>
        <span class="selectable">{{ advice }}</span>
      </div>
      <button v-if="analyzing" class="link-button" @click="stopAnalysis">停止</button>
    </div>
    <section class="cleanup-files">
      <div class="section-heading review-heading">
        <h2>缓存与日志<span>{{ data.count ?? 0 }} 项 · {{ size(data.amount) }}</span>
          <small v-if="priority === 'files' && data.count" class="recommended">建议先看</small>
        </h2>
        <div class="inline-actions">
          <select v-model="source" aria-label="清理来源" :disabled="disabled">
            <option value="all">全部来源</option><option value="codex">Codex</option><option value="claude">Claude Code</option>
          </select>
          <select v-model.number="days" aria-label="文件时间" :disabled="disabled">
            <option v-for="n in [1, 7, 30, 90]" :key="n" :value="n">{{ n }} 天前</option>
          </select>
        </div>
      </div>
      <div v-if="data.rows.length" class="file-choices">
        <p v-if="offset || data.more" class="secondary">分组和勾选仅限本页，翻页会清除本页的文件选择。</p>
        <SelectionRows v-if="data.rows.length <= 3" v-model="checked" :items="data.rows" :disabled="disabled" :at-limit="remaining <= 0"/>
        <template v-else v-for="group in groups" :key="group.name">
          <div class="plan-item file-group">
            <label>
              <input type="checkbox" :aria-label="group.name" :checked="group.selected === group.rows.length"
                :indeterminate="!!group.selected && group.selected < group.rows.length"
                :disabled="disabled || (!group.selected && group.rows.length > remaining)"
                @change="toggleGroup(group.rows, group.selected)">
              <Mark :kind="group.source"/>
              <span><b>{{ group.name }}</b><small>{{ group.selected ? '已选 ' + group.selected + ' / ' : '' }}{{ group.rows.length }} 项 · {{ group.impact }}</small></span>
              <b>{{ size(group.amount) }}</b>
            </label>
            <button :aria-expanded="expanded.includes(group.name)" class="finder" :aria-label="'查看明细 ' + group.name"
              @click="toggle(group.name)"><ChevronRight :size="16" class="disclosure"/></button>
          </div>
          <div v-if="expanded.includes(group.name)" class="file-children">
            <SelectionRows v-model="checked" :items="group.rows" :disabled="disabled" :at-limit="remaining <= 0"/>
          </div>
        </template>
      </div>
      <p v-else-if="busy" class="secondary">正在核对缓存和日志…</p>
      <p v-else class="secondary empty-files">
        <ShieldCheck :size="15"/>
        {{ data.shorterCount ? days + ' 天前没有可选文件。' : '暂无可清理的缓存或日志，会话与配置已保护。' }}
        <button v-if="data.shorterCount" class="link-button" @click="days = 1">
          查看 1 天前的 {{ data.shorterCount }} 项 · {{ size(data.shorterAmount) }}
        </button>
      </p>
      <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="page"/>
    </section>
    <OldTasks v-if="source !== 'claude'" :key="source" v-model="work" :priority="priority === 'tasks'"
      :at-limit="remaining <= 0" @totals="taskTotals = $event"/>
    <div class="review-buttons">
      <span aria-live="polite">已选 <b>{{ selection.length }} 项 · {{ size(amount) }}</b>{{ remaining <= 0 ? '（已达上限）' : '' }}</span>
      <button v-if="selection.length" class="link-button" :disabled="disabled" @click="clear">清空选择</button>
      <button class="pill primary" :disabled="disabled || !selection.length || remaining < 0" @click="submit">
        <Trash2 :size="15"/>移入废纸篓…
      </button>
    </div>
  </section>
</template>

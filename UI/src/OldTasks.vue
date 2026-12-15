<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowReactive, watch } from 'vue'
import { ChevronRight, FolderClock, FolderSearch, ShieldCheck } from '@lucide/vue'
import { size, when, type Inspection, type OldTask, type WorkSelection } from './model'
import { call, moving, reveal, scanning, snapshot, usePage } from './library'
import SelectionRows from './SelectionRows.vue'
import Pager from './Pager.vue'

defineProps<{ priority: boolean, atLimit: boolean }>()
const emit = defineEmits<{ totals: [value: { days: number, count: number, amount: number }] }>()
const selected = defineModel<WorkSelection[]>({ required: true })
const days = ref(7)
const { data, offset, busy, load } = usePage<OldTask>('tasks', () => ({ days: days.value }))
const expanded = shallowReactive(new Map<string, Inspection>())
const rows = computed(() => data.value.rows.map(task => ({ ...task, review: expanded.get(task.id) })))
const pending = ref('')
const disabled = computed(() => busy.value || moving.value || scanning.value || !!pending.value)
const scanId = snapshot.value
let revision = 0
function release(reviews: Inspection[]) {
  if (reviews.length && snapshot.value === scanId && !scanning.value) {
    void call('releaseTasks', { snapshot: scanId, inspections: reviews.map(r => r.token) })
  }
}
function reset() {
  revision++
  pending.value = ''
  selected.value = []
  release([...expanded.values()])
  expanded.clear()
}
function select(detail: Inspection, ids: string[]) {
  const retained = selected.value.filter(group => group.inspection !== detail.token)
  const rows = detail.rows.filter(row => ids.includes(row.id))
  selected.value = rows.length ? [...retained, { inspection: detail.token, rows }] : retained
}
function checked(detail: Inspection) {
  return selected.value.find(group => group.inspection === detail.token)?.rows.map(row => row.id) ?? []
}
async function toggle(id: string) {
  if (disabled.value) return
  const current = expanded.get(id)
  if (current) {
    select(current, [])
    expanded.delete(id)
    release([current])
    return
  }
  const ticket = ++revision
  pending.value = id
  const detail = await call<Inspection>('inspectTask', { snapshot: scanId, days: days.value, id })
  if (ticket !== revision) {
    if (detail) release([detail])
    return
  }
  pending.value = ''
  if (detail) {
    expanded.set(id, detail)
    await nextTick()
    document.getElementById('task-' + id)?.scrollIntoView({ block: 'nearest' })
  }
}
async function page(start: number) {
  if (disabled.value) return
  reset()
  await load(start)
}
watch(data, value => emit('totals', {
  days: days.value, count: value.reviewable ?? 0, amount: value.amount ?? 0,
}))
watch([days, scanning], reset)
onBeforeUnmount(reset)
</script>

<template>
  <section class="old-tasks">
    <div class="section-heading review-heading">
      <h2>Codex 旧任务<span>{{ data.reviewable ?? 0 }} 个 · {{ size(data.amount) }}</span>
        <small v-if="priority && data.reviewable" class="recommended">建议先看</small>
      </h2>
      <select v-model.number="days" aria-label="任务时间" :disabled="disabled">
        <option v-for="n in [7, 30, 90]" :key="n" :value="n">{{ n }} 天前</option>
      </select>
    </div>
    <p class="secondary">逐个展开核对 work 和 tmp，始终保留 outputs。
      <span v-if="data.recentCount || data.blocked" class="held-stats">已排除
        <template v-if="data.recentCount">{{ data.recentCount }} 个近期任务（{{ size(data.recent) }}）</template>
        <template v-if="data.blocked">{{ data.recentCount ? '和' : '' }}{{ data.blocked }} 个受保护目录（{{ size(data.held) }}）</template>。
      </span>
    </p>
    <article v-for="task in rows" :id="'task-' + task.id" :key="task.id" class="task-row">
      <div class="entry">
        <button class="file-row" :aria-expanded="!!task.review || pending === task.id" :disabled="disabled"
          @click="toggle(task.id)">
          <ChevronRight class="disclosure" :size="15"/>
          <FolderClock v-if="task.files" :size="18"/><ShieldCheck v-else :size="18"/>
          <span>{{ task.name }}<small>{{ task.date }} · 最近写入 {{ when(task.modified) }} · 保留 outputs {{ size(task.kept) }}</small></span>
          <b v-if="task.files">{{ size(task.amount) }}<small>{{ task.files.toLocaleString() }} 个文件</small></b>
          <b v-else>已保护<small>{{ size(task.held) }}</small></b>
        </button>
        <button class="finder" title="在 Finder 中查看任务" aria-label="在 Finder 中查看任务"
          @click="reveal(task.id)"><FolderSearch :size="16"/></button>
      </div>
      <p v-if="pending === task.id" class="secondary" role="status">正在核对目录内容…</p>
      <div v-if="task.review" class="expanded-task">
        <SelectionRows :model-value="checked(task.review)" :inspection="task.review" :items="task.review.rows"
          :disabled="disabled" :at-limit="atLimit" @update:model-value="select(task.review!, $event)"/>
      </div>
    </article>
    <p v-if="!busy && !data.rows.length" class="secondary">没有符合时间条件、且有独立 outputs 目录的旧任务。</p>
    <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="page"/>
  </section>
</template>

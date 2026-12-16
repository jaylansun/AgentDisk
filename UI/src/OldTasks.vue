<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowReactive, watch } from 'vue'
import { ChevronDown, ChevronRight, FolderClock, FolderSearch, ShieldCheck } from '@lucide/vue'
import { size, when, type Inspection, type OldTask, type WorkSelection } from './model'
import { call, moving, reveal, scanning, snapshot, type Results } from './library'
import SelectionRows from './SelectionRows.vue'
import Pager from './Pager.vue'

const props = defineProps<{
  data: Results<OldTask>, offset: number, busy: boolean, atLimit: boolean,
}>()
const emit = defineEmits<{ load: [offset: number] }>()
const selected = defineModel<WorkSelection[]>({ required: true })
const expanded = shallowReactive(new Map<string, Inspection>())
const showAll = ref(false)
const available = computed(() => props.data.rows.filter(task => task.files))
const protectedTasks = computed(() => props.data.rows.filter(task => !task.files))
const rows = computed(() => {
  const list = showAll.value ? available.value : available.value.slice(0, 5)
  return list.map(task => ({ ...task, review: expanded.get(task.id) }))
})
const pending = ref('')
const disabled = computed(() => props.busy || moving.value || scanning.value || !!pending.value)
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
  showAll.value = false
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
async function toggle(id: string, shortcut = false) {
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
  const detail = await call<Inspection>('inspectTask', { snapshot: scanId, id })
  if (ticket !== revision) {
    if (detail) release([detail])
    return
  }
  pending.value = ''
  if (detail) {
    expanded.set(id, detail)
    await nextTick()
    const row = document.getElementById('task-' + id)
    row?.scrollIntoView({ block: 'nearest' })
    if (shortcut) row?.querySelector<HTMLInputElement>('input:enabled')?.focus({ preventScroll: true })
  }
}
const largest = computed(() => available.value[0])
const canInspect = computed(() => !!largest.value && !expanded.has(largest.value.id) && !disabled.value)
function inspectLargest() {
  if (canInspect.value) void toggle(largest.value.id, true)
}
defineExpose({ inspectLargest, canInspect })
function page(start: number) {
  if (disabled.value) return
  reset()
  emit('load', start)
}
watch(scanning, reset)
onBeforeUnmount(reset)
</script>

<template>
  <section class="old-tasks" aria-label="Codex 旧任务">
    <template v-if="available.length">
      <div class="section-heading review-heading">
        <h2>需核对的工作文件<span>{{ data.reviewable }} 个 · {{ size(data.amount) }}</span></h2>
      </div>
    </template>
    <p v-if="available.length || data.recentCount" class="task-note">
      <span v-if="available.length">请展开后手动勾选，保留交付物（outputs）。</span>
      <span v-if="data.recentCount">{{ data.recentCount }} 个近期任务可能仍在使用，已保留 {{ size(data.recent) }}。</span>
    </p>
    <template v-if="available.length">
      <article v-for="task in rows" :id="'task-' + task.id" :key="task.id" class="task-row">
        <div class="entry">
          <button class="file-row" :aria-expanded="!!task.review || pending === task.id" :disabled="disabled"
            @click="toggle(task.id)">
            <ChevronRight class="disclosure" :size="15"/>
            <FolderClock :size="18"/>
            <span>{{ task.name }}<small>{{ task.date }} · {{ task.files.toLocaleString() }} 个文件</small></span>
            <b>{{ size(task.amount) }}</b>
          </button>
          <button class="finder" title="在 Finder 中查看任务" :aria-label="'在 Finder 中查看任务 ' + task.name"
            @click="reveal(task.id)"><FolderSearch :size="16"/></button>
        </div>
        <p v-if="pending === task.id" class="secondary" role="status">正在核对目录内容…</p>
        <div v-if="task.review" class="expanded-task">
          <p>最近写入 {{ when(task.modified, true) }} · 保留 outputs {{ size(task.kept) }}</p>
          <p>工作文件和临时文件可能含有唯一的源码或素材，请先核对。</p>
          <SelectionRows :model-value="checked(task.review)" :inspection="task.review" :items="task.review.rows"
            :disabled="disabled" :at-limit="atLimit" @update:model-value="select(task.review!, $event)"/>
        </div>
      </article>
      <button v-if="rows.length < available.length" class="link-button more-tasks" @click="showAll = true">
        显示其余 {{ available.length - rows.length }} 个任务<ChevronDown :size="14"/>
      </button>
    </template>
    <details v-if="data.blocked" class="held-stats">
      <summary><ShieldCheck :size="15"/>另有 {{ data.blocked }} 个受保护目录 · {{ size(data.held) }}<ChevronRight :size="13" class="disclosure"/></summary>
      <p>含仓库、交付物或无法完整核对的内容。</p>
      <button v-for="task in protectedTasks" :key="task.id" class="link-button" @click="reveal(task.id)">
        <FolderSearch :size="15"/>{{ task.name }} · {{ size(task.held) }}
      </button>
    </details>
    <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="page"/>
  </section>
</template>

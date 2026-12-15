<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { AppWindow, ChevronRight, Folder, FolderSearch, ShieldCheck } from '@lucide/vue'
import { size, when, type Candidate, type Inspection } from './model'
import { call, eligible, last, moving, notice, report, reveal, scan, scanning, snapshot } from './library'
import Mark from './Mark.vue'

type Plan = { token: string, rows: Candidate[] }
const props = defineProps<{
  items: Candidate[], inspection?: Inspection, days?: number, source?: string, busy?: boolean,
}>()
const emit = defineEmits<{ reviewed: [] }>()
const checked = ref<string[]>([])
const plan = ref<Plan>()
const list = ref<HTMLElement>()
const uninstall = computed(() => props.inspection?.kind === 'uninstall')
const rows = computed(() => plan.value?.rows ?? props.items.filter(s => checked.value.includes(s.id)))
const selectedSize = computed(() => size(rows.value.reduce((n, s) => n + s.amount, 0)))
const preparing = ref(false)
const disabled = computed(() => moving.value || scanning.value || preparing.value || props.busy)
const ready = computed(() => rows.value.length && (!uninstall.value || rows.value.some(s => s.kind === 'app')))
let alive = true
function show(index: number, protectedItem: boolean) {
  void call('revealInspected', {
    snapshot: snapshot.value, inspection: props.inspection?.token, protected: protectedItem, index,
  })
}
function decline() {
  if (plan.value) void call('decline', { snapshot: snapshot.value, token: plan.value.token })
  plan.value = undefined
}
watch([scanning, () => props.items], () => { decline(); checked.value = [] })
onBeforeUnmount(() => { alive = false; decline() })
async function preview() {
  if (!ready.value || disabled.value) return
  preparing.value = true
  const args = { snapshot: snapshot.value, ids: checked.value }
  const result = props.inspection
    ? await call<Plan>('previewTargets', { ...args, inspection: props.inspection.token })
    : await call<Plan>('preview', { ...args, days: props.days, source: props.source })
  preparing.value = false
  if (alive && !scanning.value) {
    plan.value = result
    if (result) await nextTick(() => list.value?.scrollIntoView({ block: 'nearest' }))
  } else if (result) void call('decline', { snapshot: args.snapshot, token: result.token })
}
async function finish() {
  if (!plan.value || disabled.value) return
  moving.value = true
  const confirmed = await call<boolean>('confirm', { snapshot: snapshot.value, token: plan.value.token })
  plan.value = undefined
  checked.value = []
  moving.value = false
  if (confirmed === false) {
    notice.value = '已取消，未移动任何文件'
    return
  }
  if (!confirmed) return
  report.value = last.value = undefined
  eligible.value = { count: 0, amount: 0 }
  emit('reviewed')
  await scan()
}
</script>

<template>
  <section ref="list" class="checklist">
    <template v-if="plan">
      <h2>{{ uninstall ? '核对卸载清单' : '核对所选项目' }}</h2>
      <p class="secondary">仅移入系统废纸篓。请在两分钟内确认，磁盘可用空间可能不变。</p>
      <p v-if="uninstall" class="secondary">保留 {{ items.length - plan.rows.length }} 项未勾选的关联数据。
        其他目录可能仍有残留，系统扩展请使用原厂卸载程序。</p>
    </template>
    <slot v-else/>
    <div class="review-list">
      <div v-for="s in plan ? plan.rows : items" :key="s.id" class="plan-item">
        <label>
          <input v-if="!plan" v-model="checked" type="checkbox" :value="s.id" :disabled="disabled" :aria-label="s.name">
          <Mark v-if="s.source" :kind="s.source"/>
          <AppWindow v-else-if="s.kind === 'app'" :size="20"/>
          <Folder v-else :size="18"/>
          <span><b>{{ s.name }}</b><small class="selectable">{{ s.path }}</small>
            <small v-if="s.examples?.length" class="file-examples">包含 {{ s.examples.join('、') }}{{ (s.files ?? 0) > s.examples.length ? ' 等' : '' }}</small>
            <small>{{ s.files != null ? s.files.toLocaleString() + ' 个文件 · ' : '' }}{{ when(s.modified, true) }} · {{ s.impact }}</small>
          </span>
          <b>{{ size(s.amount) }}</b>
        </label>
        <button type="button" class="finder" title="在 Finder 中显示" :aria-label="'在 Finder 中显示 ' + s.name"
          @click="inspection ? show(items.findIndex(item => item.id === s.id), false) : reveal(s.id)">
          <FolderSearch :size="15"/>
        </button>
      </div>
      <slot v-if="!items.length" name="empty"/>
    </div>
    <div v-for="(item, index) in inspection?.protected" :key="item.path" class="protected-item">
      <ShieldCheck :size="15"/><span>{{ item.reason }}<small class="selectable">{{ item.path }}</small></span>
      <button type="button" class="finder" aria-label="在 Finder 核对保留项" title="在 Finder 中显示"
        @click="show(index, true)"><FolderSearch :size="15"/></button>
    </div>
    <slot v-if="!plan" name="pager"/>
    <div v-if="items.length" class="review-buttons">
      <span aria-live="polite">{{ uninstall && !ready ? '请先勾选应用本体' : '已选 ' + rows.length + ' 项 · ' + selectedSize }}</span>
      <template v-if="plan">
        <button class="pill neutral" :disabled="disabled" @click="decline">返回修改</button>
        <button class="pill primary" :disabled="disabled" @click="finish">
          {{ uninstall ? '确认卸载…' : '移入废纸篓…' }}
        </button>
      </template>
      <button v-else class="pill primary" :disabled="disabled || !ready" @click="preview">
        {{ uninstall ? '预览卸载' : '预览所选' }}<ChevronRight :size="14"/>
      </button>
    </div>
  </section>
</template>

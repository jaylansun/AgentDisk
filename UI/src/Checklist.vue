<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronRight } from '@lucide/vue'
import { size, type Candidate, type Inspection } from './model'
import { call, finishMove, moving, scanning, snapshot } from './library'
import SelectionRows from './SelectionRows.vue'

type Plan = { token: string, rows: Candidate[] }
const props = defineProps<{ items: Candidate[], inspection: Inspection }>()
const emit = defineEmits<{ reviewed: [] }>()
const checked = ref<string[]>([])
const plan = ref<Plan>()
const list = ref<HTMLElement>()
const rows = computed(() => plan.value?.rows ?? props.items.filter(s => checked.value.includes(s.id)))
const selectedSize = computed(() => size(rows.value.reduce((n, s) => n + s.amount, 0)))
const preparing = ref(false)
const disabled = computed(() => moving.value || scanning.value || preparing.value)
const ready = computed(() => rows.value.some(s => s.kind === 'app'))
let alive = true
function decline() {
  if (plan.value) void call('decline', { snapshot: snapshot.value, token: plan.value.token })
  plan.value = undefined
}
watch([scanning, () => props.items], () => { decline(); checked.value = [] })
onBeforeUnmount(() => { alive = false; decline() })
async function preview() {
  if (!ready.value || disabled.value) return
  preparing.value = true
  const args = { snapshot: snapshot.value, ids: checked.value, inspection: props.inspection.token }
  const result = await call<Plan>('previewTargets', args)
  preparing.value = false
  if (alive && !scanning.value) {
    plan.value = result
    if (result) await nextTick(() => list.value?.scrollIntoView({ block: 'nearest' }))
  } else if (result) void call('decline', { snapshot: args.snapshot, token: result.token })
}
async function finish() {
  if (!plan.value || disabled.value) return
  await finishMove(plan.value.token, () => emit('reviewed'))
  plan.value = undefined
}
</script>

<template>
  <section ref="list" class="checklist">
    <template v-if="plan">
      <h2>核对卸载清单</h2>
      <p class="secondary">仅移入系统废纸篓。请在两分钟内确认，磁盘可用空间可能不变。</p>
      <p class="secondary">保留 {{ items.length - plan.rows.length }} 项未勾选的关联数据。
        其他目录可能仍有残留，系统扩展请使用原厂卸载程序。</p>
    </template>
    <slot v-else/>
    <div class="review-list">
      <SelectionRows v-model="checked" :items="items" :inspection="inspection" :preview="plan?.rows" :disabled="disabled"/>
    </div>
    <div v-if="items.length" class="review-buttons">
      <span aria-live="polite">{{ !ready ? '请先勾选应用本体' : '已选 ' + rows.length + ' 项 · ' + selectedSize }}</span>
      <template v-if="plan">
        <button class="pill neutral" :disabled="disabled" @click="decline">返回修改</button>
        <button class="pill primary" :disabled="disabled" @click="finish">确认卸载…</button>
      </template>
      <button v-else class="pill primary" :disabled="disabled || !ready" @click="preview">
        预览卸载<ChevronRight :size="14"/>
      </button>
    </div>
  </section>
</template>

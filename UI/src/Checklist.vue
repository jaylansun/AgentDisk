<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronRight } from '@lucide/vue'
import { size, type Candidate, type Inspection, type MoveOutcome } from './model'
import { call, finishMove, moving, scanning, snapshot } from './library'
import SelectionRows from './SelectionRows.vue'

type Plan = { token: string, rows: Candidate[] }
const props = defineProps<{ items: Candidate[], inspection: Inspection }>()
const emit = defineEmits<{ reviewed: [result: MoveOutcome] }>()
const checked = ref<string[]>([])
const plan = ref<Plan>()
const list = ref<HTMLElement>()
const rows = computed(() => plan.value?.rows ?? props.items.filter(s => checked.value.includes(s.id)))
const selectedSize = computed(() => size(rows.value.reduce((n, s) => n + s.amount, 0)))
const preparing = ref(false)
const disabled = computed(() => moving.value || scanning.value || preparing.value)
const retry = computed(() => props.inspection.kind === 'codexRetry')
const manual = computed(() => ['task', 'project', 'manifest'].includes(props.inspection.kind))
const ready = computed(() => manual.value || retry.value ? rows.value.length > 0 : rows.value.some(s => s.kind === 'app'))
const profile = computed(() => props.items.find(s => s.kind === 'profile'))
const standard = computed(() => props.items.filter(s => s.kind !== 'profile'))
const selectedStandard = computed(() => standard.value.every(item => checked.value.includes(item.id)))
function toggleStandard() {
  const sensitive = profile.value && checked.value.includes(profile.value.id) ? [profile.value.id] : []
  checked.value = selectedStandard.value ? sensitive : [...sensitive, ...standard.value.map(s => s.id)]
}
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
  await finishMove(plan.value.token, result => emit('reviewed', result))
  plan.value = undefined
}
</script>

<template>
  <section ref="list" class="checklist">
    <template v-if="plan">
      <h2>{{ manual ? '核对所选项目' : retry ? '核对残留清单' : '核对卸载清单' }}</h2>
      <p class="secondary">仅移入系统废纸篓。请在两分钟内确认，磁盘可用空间可能不变。</p>
      <p v-if="profile" class="uninstall-note" role="status">{{ plan.rows.some(row => row.kind === 'profile')
        ? '将移走整个 ~/.codex，包括会话、登录信息和工作树。请先备份需要保留的内容。'
        : '将保留 ~/.codex，包括会话、登录信息和工作树。' }}</p>
      <p v-if="items.length > plan.rows.length" class="secondary">保留 {{ items.length - plan.rows.length }} 项未勾选的关联数据。</p>
    </template>
    <template v-else>
      <slot/>
      <div v-if="inspection.kind === 'codexUninstall' && standard.length > 1" class="uninstall-status">
        <span>{{ profile ? '~/.codex 需单独勾选' : '请核对每一项关联数据' }}</span>
        <button class="link-button" :disabled="disabled" @click="toggleStandard">{{ selectedStandard
          ? '取消勾选本体和关联数据' : '勾选本体和关联数据' }}</button>
      </div>
    </template>
    <div class="review-list">
      <SelectionRows v-model="checked" :items="items" :inspection="inspection" :preview="plan?.rows"
        :at-limit="checked.length >= 50" :disabled="disabled"/>
    </div>
    <div v-if="items.length" class="review-buttons">
      <span aria-live="polite">{{ ready ? '已选 ' + rows.length + ' 项 · ' + selectedSize
        : manual ? '仅选择确认不再需要的项目' : retry ? '请勾选要清理的残留' : '请先勾选应用本体' }}</span>
      <template v-if="plan">
        <button class="pill neutral" :disabled="disabled" @click="decline">返回修改</button>
        <button class="pill primary" :disabled="disabled" @click="finish">{{ manual ? '移入废纸篓…' : retry ? '确认清理…' : '确认卸载…' }}</button>
      </template>
      <button v-else class="pill primary" :disabled="disabled || !ready" @click="preview">
        {{ retry || manual ? '预览清理' : '预览卸载' }}<ChevronRight :size="14"/>
      </button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronRight, FolderSearch, ShieldCheck } from '@lucide/vue'
import { size, when, type Candidate } from './model'
import { call, eligible, last, moving, notice, report, reveal, scan, scanning, snapshot, usePage } from './library'
import Mark from './Mark.vue'
import Pager from './Pager.vue'

type Plan = { token: string, rows: Candidate[] }
const emit = defineEmits<{ reviewed: [] }>()
const checked = ref<string[]>([])
const plan = ref<Plan>()
const { data, offset, busy, load } = usePage<Candidate>('candidates', () => ({}))
const rows = computed(() => plan.value?.rows ?? data.value.rows.filter(s => checked.value.includes(s.id)))
const selectedSize = computed(() => size(rows.value.reduce((n, s) => n + s.amount, 0)))
const preparing = ref(false)
const disabled = computed(() => moving.value || scanning.value || preparing.value || busy.value)
let alive = true
function decline() {
  if (plan.value) void call('decline', { snapshot: snapshot.value, token: plan.value.token })
  plan.value = undefined
}
watch(scanning, flag => { if (flag) { decline(); checked.value = [] } })
onBeforeUnmount(() => { alive = false; decline() })
async function preview() {
  if (!checked.value.length || disabled.value) return
  preparing.value = true
  const result = await call<Plan>('preview', { snapshot: snapshot.value, ids: checked.value })
  preparing.value = false
  if (alive && !scanning.value) plan.value = result
  else if (result) void call('decline', { snapshot: snapshot.value, token: result.token })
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
  <section class="review-view">
    <h2>{{ plan ? '核对所选项目' : '可审查的缓存与日志' }}</h2>
    <p class="secondary">{{ plan ? '请在两分钟内确认。仅移入系统废纸篓，可用空间可能不变。' :
      '仅列出已识别且至少 30 天未修改的缓存和历史日志。聊天记录、配置、源码、成果及保留项均受保护。' }}</p>
    <div class="review-list">
      <label v-for="s in plan ? plan.rows : data.rows" :key="s.id" class="plan-item">
        <input v-if="!plan" v-model="checked" type="checkbox" :value="s.id" :disabled="disabled" :aria-label="s.name">
        <Mark :kind="s.source"/>
        <span><b>{{ s.name }}</b><small class="selectable">{{ s.path }}</small>
          <small>{{ when(s.modified, true) }} · {{ s.impact }}</small>
        </span>
        <b>{{ size(s.amount) }}</b>
        <button type="button" class="finder" title="在 Finder 中显示" aria-label="在 Finder 中显示"
          @click.prevent="reveal(s.id)"><FolderSearch :size="15"/></button>
      </label>
      <div v-if="!busy && !data.rows.length" class="empty"><ShieldCheck/>没有符合条件的清理项
        <p class="secondary">可以在磁盘分析中定位占用较大的文件。</p>
      </div>
    </div>
    <Pager v-if="!plan" :offset="offset" :length="data.rows.length" :more="data.more"
      @load="checked = []; load($event)"/>
    <div v-if="data.rows.length" class="review-buttons">
      <span aria-live="polite">已选 {{ rows.length }} 项 · {{ selectedSize }}</span>
      <template v-if="plan">
        <button class="pill neutral" :disabled="disabled" @click="decline">返回修改</button>
        <button class="pill primary" :disabled="disabled" @click="finish">移入废纸篓…</button>
      </template>
      <button v-else class="pill primary" :disabled="disabled || !rows.length" @click="preview">
        预览所选<ChevronRight :size="14"/>
      </button>
    </div>
    <p v-if="eligible.count" class="quiet-note">
      <ShieldCheck :size="15"/>共 {{ eligible.count }} 项 · {{ size(eligible.amount) }}。只处理本页勾选的文件，执行前会重新核对。
    </p>
  </section>
</template>

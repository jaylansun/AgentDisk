<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { ArrowLeft } from '@lucide/vue'
import { size, type ComparedFile, type Comparison, type MediaSummary } from './model'
import { call, cancelComparison, comparing, moving, notice, scanning, snapshot } from './library'
import MediaGroup from './MediaGroup.vue'
import Pager from './Pager.vue'

const props = defineProps<{ summary: MediaSummary, pairs: MediaSummary }>()
const emit = defineEmits<{ back: [] }>()
const selected = defineModel<ComparedFile[]>({ required: true })
const result = shallowRef<Comparison>()
const offset = ref(0)
const loading = ref(false)
const scanId = snapshot.value
const full = ref(false)
const attempted = ref(false)
const token = computed(() => result.value?.token)
const disabled = computed(() => !!comparing.value || moving.value || scanning.value || loading.value)
let active = true
defineExpose({ token })

function release(data?: Comparison) {
  if (data && snapshot.value === scanId) void call('releaseMedia', { snapshot: scanId, inspection: data.token })
}
async function compare(scope: 'all' | 'pairs') {
  if (disabled.value || selected.value.length) return
  const stats = scope === 'pairs' ? props.pairs : props.summary
  if (!stats.count) return
  release(result.value)
  result.value = undefined
  offset.value = 0
  full.value = scope === 'all'
  attempted.value = true
  notice.value = ''
  comparing.value = { done: 0, total: stats.logical }
  const data = await call<Comparison>('compareMedia', { snapshot: scanId, scope })
  comparing.value = undefined
  if (!active || snapshot.value !== scanId) return release(data)
  if (data) result.value = data
}
async function page(start: number) {
  if (disabled.value || !token.value) return
  loading.value = true
  const data = await call<Comparison>('mediaPage', { snapshot: scanId, inspection: token.value, offset: start })
  if (active && data && snapshot.value === scanId) {
    selected.value = []
    result.value = data
    offset.value = start
  }
  loading.value = false
}
onMounted(() => { if (props.pairs.count) void compare('pairs') })
onBeforeUnmount(() => {
  active = false
  if (comparing.value) void cancelComparison()
  release(result.value)
  selected.value = []
})
</script>

<template>
  <section class="media-review" aria-label="媒体内容比对">
    <div class="subhead">
      <button class="link-button" :disabled="disabled" @click="emit('back')"><ArrowLeft :size="15"/>返回建议</button>
      <h3>媒体内容比对</h3>
    </div>
    <p class="context-note">仅在本机逐个比对同大小的 Codex 媒体（≥ 1 MiB），不上传、不保存指纹。</p>
    <p v-if="summary.limited" class="secondary">已达到 5 万个媒体文件上限，本次只比对已索引部分。</p>
    <div v-if="comparing" class="compare-progress" role="status">
      <progress aria-label="本机比对进度" :max="comparing.total" :value="comparing.done"/>
      <span>已读取 {{ size(comparing.done) }} / {{ size(comparing.total) }}</span>
      <button class="link-button" @click="cancelComparison">停止比对</button>
    </div>
    <div v-else-if="!result" class="compare-progress">
      <span v-if="attempted">未完成比对，未移动文件。</span>
      <span v-else>没有可手选的工作副本。可比对全部同大小媒体，仅查看结果。</span>
      <button v-if="pairs.count" class="inspect-button" @click="compare('pairs')">重新核对工作副本</button>
    </div>
    <template v-else>
      <h3 class="compare-summary" role="status">
        {{ result.count ? result.count + ' 组内容相同 · ' + result.copies + ' 个额外副本' : '未发现内容相同的媒体' }}
      </h3>
      <p class="secondary">已比对 {{ result.inspected }} 个，跳过 {{ result.skipped }} 个。
        <template v-if="result.selectable">可手选 {{ size(result.selectable) }}，仅限同一旧任务的 outputs 中已有相同文件的工作副本。</template>
        <template v-else-if="result.count">没有符合移走条件的工作副本。近期任务和交付物始终保留。</template>
      </p>
      <MediaGroup v-for="group in result.rows" :key="group.index" v-model="selected" :inspection="result.token"
        :group="group" :disabled="disabled"/>
      <Pager :offset="offset" :length="result.rows.length" :more="result.more" @load="page"/>
    </template>
    <div v-if="!comparing && (!full || !result) && summary.count > pairs.count" class="compare-progress">
      <button class="link-button" :disabled="disabled || !!selected.length" @click="compare('all')">
        比对全部 {{ summary.count.toLocaleString() }} 份同大小媒体（{{ size(summary.logical) }}）…
      </button>
      <small>含近期任务和生成图片，受保护文件仅供查看。</small>
    </div>
  </section>
</template>

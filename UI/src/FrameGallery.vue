<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowReactive, watch } from 'vue'
import { ArrowLeft, ChevronLeft, ChevronRight, ZoomIn } from '@lucide/vue'
import { call, moving, scanning, snapshot, viewingPicture } from './library'
import type { PictureGroup, PictureSample } from './model'

const props = defineProps<{ row: PictureGroup, page: string, samples: PictureSample[] }>()
const emit = defineEmits<{ close: [], show: [index: number] }>()
const scan = snapshot.value
const step = 12
const number = ref(1)
const draft = ref<number | string>(1)
const pages = computed(() => Math.ceil(props.row.count / step))
const start = computed(() => (number.value - 1) * step)
const end = computed(() => Math.min(start.value + step, props.row.count))
const busy = computed(() => moving.value || scanning.value || snapshot.value !== scan)
const images = shallowReactive(new Map<number, PictureSample>())
const loading = ref(false)
let alive = true
const frames = computed(() => Array.from({ length: end.value - start.value }, (_, i) => {
  const index = start.value + i
  const sample = props.row.samples.indexOf(index)
  return { index, image: sample < 0 ? images.get(index) : props.samples[sample] }
}))

// Retain only this page and the parent's three samples. Finish at most one
// pending decode when the user changes pages or opens the large viewer.
watch([frames, busy, viewingPicture, loading], async () => {
  if (busy.value || viewingPicture.value || loading.value) return
  const next = frames.value.find(item => !item.image)
  if (!next) return
  loading.value = true
  const index = next.index
  const image = await call<PictureSample>('pictureThumbnail', {
    snapshot: scan, page: props.page, id: props.row.id, index, large: false,
  })
  if (alive && scan === snapshot.value && index >= start.value && index < end.value) {
    images.set(index, image ?? { reason: '预览失效，请重新打开' })
  }
  loading.value = false
}, { immediate: true })

function go(target: number) {
  if (!busy.value && Number.isInteger(target) && target >= 1 && target <= pages.value && target !== number.value) {
    images.clear()
    number.value = target
  }
  draft.value = number.value
}
onBeforeUnmount(() => { alive = false })
</script>

<template>
  <div class="frame-toolbar">
    <button class="link-button" :disabled="busy" @click="emit('close')"><ArrowLeft :size="14"/>返回抽样</button>
    <span role="status">{{ start + 1 }}–{{ end }} / {{ row.count }} 张</span>
    <div class="frame-pages">
      <button class="link-button" aria-label="上一页图片" :disabled="busy || number === 1" @click="go(number - 1)">
        <ChevronLeft :size="16"/>
      </button>
      <input type="number" aria-label="图片页码" title="输入页码，按回车跳转" min="1" :max="pages" v-model="draft" :disabled="busy"
        :style="{ width: Math.max(4, String(pages).length + 2) + 'ch' }"
        @focus="($event.target as HTMLInputElement).select()" @change="go(Number(draft))" @keydown.enter.prevent="go(Number(draft))"/>
      <span>/ {{ pages }} 页</span>
      <button class="link-button" aria-label="下一页图片" :disabled="busy || number === pages" @click="go(number + 1)">
        <ChevronRight :size="16"/>
      </button>
    </div>
  </div>
  <div class="frame-grid">
    <button v-for="{ index, image } in frames" :key="index" class="picture-sample"
      :aria-label="'放大查看 ' + row.name + ' 第 ' + (index + 1) + ' 张'" :disabled="busy || !image?.src"
      @click="emit('show', index)">
      <template v-if="image?.src">
        <img :src="image.src" alt="" draggable="false"/>
        <span>{{ index + 1 }}</span>
        <ZoomIn :size="16"/>
      </template>
      <small v-else :title="image?.reason">{{ image?.reason ? '第 ' + (index + 1) + ' 张 · ' + image.reason : '载入中…' }}</small>
    </button>
  </div>
</template>

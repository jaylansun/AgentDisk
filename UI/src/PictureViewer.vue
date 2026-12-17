<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef } from 'vue'
import { ChevronLeft, ChevronRight, FolderSearch, X } from '@lucide/vue'
import { size, type PictureGroup } from './model'
import { call, reveal, snapshot, viewingPicture } from './library'

type Preview = { src?: string, name: string, width: number, height: number, amount: number, reveal: string, reason?: string }
const props = defineProps<{ page: string }>()
const dialog = ref<HTMLDialogElement>()
const current = shallowRef<PictureGroup>()
const image = shallowRef<Preview>()
const position = ref(0)
let revision = 0

async function show(row: PictureGroup, index: number) {
  if (!row || index < 0 || index >= row.count) return
  const ticket = ++revision
  current.value = row
  position.value = index
  image.value = undefined
  if (!dialog.value?.open) dialog.value?.showModal()
  viewingPicture.value = true
  const detail = await call<Preview>('pictureThumbnail', {
    snapshot: snapshot.value, page: props.page, id: row.id, index, large: true,
  })
  if (ticket === revision) {
    if (detail) image.value = detail
    else dialog.value?.close()
  }
}

function step(delta: number) {
  if (current.value && image.value) void show(current.value, position.value + delta)
}
function close() {
  viewingPicture.value = false
  revision++
  current.value = image.value = undefined
}
onBeforeUnmount(close)
defineExpose({ show })
</script>

<template>
  <dialog class="picture-viewer" ref="dialog" aria-label="放大预览" @close="close"
    @keydown.stop @keydown.left.prevent="step(-1)" @keydown.right.prevent="step(1)">
    <template v-if="current">
      <header>
        <b class="truncate">{{ image?.name ?? current.name }}</b>
        <button v-if="image?.reveal" class="finder" aria-label="定位这张图片" @click="reveal(image.reveal)"><FolderSearch :size="16"/></button>
        <button class="close" autofocus aria-label="关闭大图" @click="dialog?.close()"><X :size="16"/></button>
      </header>
      <div class="enlarged">
        <img v-if="image?.src" :src="image.src" :alt="image.name" draggable="false"/>
        <p v-else role="status">{{ image?.reason ?? '载入中…' }}</p>
      </div>
      <footer>
        <span>{{ image?.src ? image.width + ' × ' + image.height + ' · ' + size(image.amount) : '' }}</span>
        <template v-if="current.count > 1">
          <button class="link-button" :disabled="!image || !position" aria-label="上一张" @click="step(-1)"><ChevronLeft :size="17"/></button>
          <span>{{ position + 1 }} / {{ current.count }}</span>
          <button class="link-button" :disabled="!image || position + 1 >= current.count" aria-label="下一张" @click="step(1)"><ChevronRight :size="17"/></button>
          <input type="range" aria-label="定位帧" min="0" :max="current.count - 1" :value="position"
            @change="show(current, Number(($event.target as HTMLInputElement).value))"/>
        </template>
      </footer>
    </template>
  </dialog>
</template>

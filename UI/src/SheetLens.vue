<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef, useId } from 'vue'

const props = defineProps<{ sheet: HTMLElement }>()
const lens = shallowRef<{ id: string, image: string, box: { x: number, y: number, width: number, height: number } }>()
const prefix = 'ad-sheet-lens-' + useId()
const ready = ref<string>()
let revision = 0
const host = props.sheet.closest<HTMLElement>('.ad-window')
const reduce = matchMedia('(prefers-reduced-transparency: reduce), (prefers-contrast: more)')
const scale = 36

// The texture contains only directions (RG), defocus (B) and coverage (A).
// The SVG filter samples the actual document, including its current scroll position.
function normals(width: number, height: number, radius: number) {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const context = canvas.getContext('2d')
  if (!context) return
  const field = context.createImageData(width, height)
  const bevel = Math.min(radius, 14)
  const n = 1.48
  for (let y = 0; y < height; y++) {
    const dy = y + .5 - height / 2
    const ny = Math.sign(dy) * Math.max(0, Math.abs(dy) - height / 2 + radius)
    for (let x = 0; x < width; x++) {
      const dx = x + .5 - width / 2
      const nx = Math.sign(dx) * Math.max(0, Math.abs(dx) - width / 2 + radius)
      const length = Math.sqrt(nx * nx + ny * ny)
      const depth = radius - length
      if (depth < 0) continue
      const i = 4 * (y * width + x)
      let shift = 0
      if (depth < bevel) {
        // Snell's law at a rounded edge. The flat center has no displacement.
        const sinI = 1 - depth / bevel
        const bend = Math.asin(sinI) - Math.asin(sinI / n)
        shift = 255 * 14 * Math.tan(bend) / (scale * length)
      }
      field.data[i] = 127.5 - nx * shift
      field.data[i + 1] = 127.5 - ny * shift
      const t = Math.min(1, Math.max(0, (depth - 3) / (bevel - 3)))
      field.data[i + 2] = 255 * t * t * (3 - 2 * t)
      field.data[i + 3] = 255
    }
  }
  context.putImageData(field, 0, 0)
  return canvas.toDataURL()
}

function clearLens() {
  host?.style.removeProperty('--sheet-filter')
  lens.value = undefined
}

function measure() {
  const sheet = props.sheet
  const width = sheet.offsetWidth, height = sheet.offsetHeight
  if (reduce.matches || !width || !height) {
    clearLens()
    return
  }
  const box = { x: sheet.offsetLeft, y: sheet.offsetTop, width, height }
  const old = lens.value
  if (old && old.box.x === box.x && old.box.y === box.y && old.box.width === width &&
      old.box.height === height) return
  const image = old && old.box.width === width && old.box.height === height
    ? old.image : normals(width, height, parseFloat(getComputedStyle(sheet).borderRadius))
  if (!image) return clearLens()
  // WebKit can retain the previous feImage surface when only its bounds change.
  // Replace the filter and its URL together when a search changes the sheet size.
  const id = prefix + '-' + ++revision
  lens.value = { id, box, image }
  host?.style.setProperty('--sheet-filter', 'url(#' + id + ')')
  // WebKit doesn't dispatch load on feImage. Keep the regular panel surface
  // until the map is decoded and the new filter has had a rendering pass.
  const map = new Image()
  map.src = image
  map.decode().then(() => {
    const activate = () => { if (lens.value?.id === id) ready.value = id }
    // A fully hidden WKWebView suspends animation frames. Keep its decoded
    // lens current for the next window snapshot or return from the menu bar.
    if (document.hidden) activate()
    else requestAnimationFrame(activate)
  }).catch(() => {
    if (lens.value?.id === id) clearLens()
  })
}
// A search response can replace the entire list between two WebKit frames.
// Update the mask in that DOM update, before the resize notification arrives.
const content = new MutationObserver(measure)
const observer = new ResizeObserver(measure)
onMounted(() => {
  content.observe(props.sheet, { childList: true, subtree: true, characterData: true })
  observer.observe(props.sheet)
  if (props.sheet.parentElement) observer.observe(props.sheet.parentElement)
  reduce.addEventListener('change', measure)
  measure()
})
onBeforeUnmount(() => {
  clearLens()
  content.disconnect()
  observer.disconnect()
  reduce.removeEventListener('change', measure)
})
</script>

<template>
  <svg v-if="lens" class="sheet-lens" :class="{ ready: ready === lens.id }" width="0" height="0" aria-hidden="true">
    <defs>
      <filter :id="lens.id" :key="lens.id" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB">
        <feImage v-bind="lens.box" :href="lens.image" preserveAspectRatio="none" result="field"/>
        <!-- Defocus the sample before bending it. A sharp glyph should never be
             magnified around the rim, even when a text row crosses the edge. -->
        <feGaussianBlur v-bind="lens.box" in="SourceGraphic" stdDeviation="4" edgeMode="duplicate" result="soft"/>
        <feDisplacementMap v-bind="lens.box" in="soft" in2="field" :scale="scale"
          xChannelSelector="R" yChannelSelector="G" result="rays"/>
        <feComposite v-bind="lens.box" in="rays" in2="field" operator="in" result="edge"/>
        <feColorMatrix v-bind="lens.box" in="field" type="matrix" result="inside"
          values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 1 0 0"/>
        <feGaussianBlur v-bind="lens.box" in="SourceGraphic" stdDeviation="15" edgeMode="duplicate" result="blur"/>
        <feComposite v-bind="lens.box" in="blur" in2="inside" operator="in" result="center"/>
        <feMerge>
          <feMergeNode in="SourceGraphic"/>
          <feMergeNode in="edge"/>
          <feMergeNode in="center"/>
        </feMerge>
      </filter>
    </defs>
  </svg>
</template>

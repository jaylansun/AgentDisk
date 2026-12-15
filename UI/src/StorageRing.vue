<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { capacity, distribution, size, used, type Category } from './model'

const props = defineProps<{ highlight?: Category }>()
const emit = defineEmits<{ choose: [category: Category] }>()
const hover = ref<string>()
const active = computed(() => distribution.find(part => part.id === (hover.value ?? props.highlight)))
const uid = 'ad-ring-' + useId()

// Slightly rounded corners leave the segment angles proportional to storage use.
function arc(start: number, end: number) {
  const point = (a: number, r: number) => [120 + r * Math.sin(a), 120 - r * Math.cos(a)].join(' ')
  const large = end - start > Math.PI ? 1 : 0
  const r = 110, inner = 79, corner = 4
  const a = start + .012, b = end - .012
  const da = corner / r, db = corner / inner
  return [
    'M', point(a, r - corner), 'Q', point(a, r), point(a + da, r),
    'A', r, r, 0, large, 1, point(b - da, r), 'Q', point(b, r), point(b, r - corner),
    'L', point(b, inner + corner), 'Q', point(b, inner), point(b - db, inner),
    'A', inner, inner, 0, large, 0, point(a + db, inner), 'Q', point(a, inner), point(a, inner + corner), 'Z',
  ].join(' ')
}
let angle = 0
const slices = distribution.map(part => {
  const from = angle
  angle += part.amount / capacity * 2 * Math.PI
  return { ...part, path: arc(from, angle) }
})
</script>

<template>
  <div class="ring" @mouseleave="hover = undefined">
    <svg viewBox="0 0 240 240" role="img" :aria-label="'已使用 ' + size(used) + '，总容量 ' + size(capacity)">
      <defs>
        <linearGradient v-for="part in slices" :id="uid+part.id" :key="part.id" x1=".13" y1=".05" x2=".8" y2="1">
          <stop :stop-color="'var(--'+part.color+'-top)'"/>
          <stop offset="1" :stop-color="'var(--'+part.color+')'"/>
        </linearGradient>
      </defs>
      <path v-for="slice in slices" :key="slice.id" :d="slice.path" :fill="'url(#'+uid+slice.id+')'"
        :class="{ faded: active && active.id !== slice.id, chosen: active?.id === slice.id, interactive: slice.id !== 'free' }"
        @mouseenter="hover = slice.id" @click="slice.id !== 'free' && emit('choose', slice.id)"/>
    </svg>
    <div class="ring-label">
      <strong v-if="active" class="amount">{{ size(active.amount) }}</strong>
      <strong v-else>{{ Math.round(used / capacity * 100) }}<small>%</small></strong>
      <span>{{ active?.label ?? '已使用' }}</span>
    </div>
  </div>
</template>

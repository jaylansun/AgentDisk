<script setup lang="ts">
import { computed, useId } from 'vue'
import { size } from './model'

const props = defineProps<{ trend: number[], color: string }>()
const uid = 'ad-plot-' + useId()
const curve = computed(() => {
  const min = Math.min(...props.trend)
  const range = Math.max(...props.trend) - min || 1
  const step = 106 / (props.trend.length - 1)
  const y = props.trend.map(n => 27 - (n - min) * 22 / range)
  // A horizontal tangent at each sample keeps the curve inside its observed range.
  return y.slice(1).reduce((path, v, i) => {
    const x = step * (i + .5) + 1
    return path + ' C' + [x, y[i], x, v, step * (i + 1) + 1, v].join(' ')
  }, 'M1 ' + y[0])
})
</script>

<template>
  <svg viewBox="0 0 108 34" class="spark" :style="{ color: 'var(--'+color+')' }" role="img"
    :aria-label="'占用趋势，从 ' + size(trend[0]) + ' 到 ' + size(trend[trend.length-1])">
    <defs>
      <linearGradient :id="uid" x1="0" x2="0" y1="0" y2="1">
        <stop stop-color="currentColor" stop-opacity=".24"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/>
      </linearGradient>
    </defs>
    <path :d="curve+' V34 H1 Z'" :fill="'url(#'+uid+')'"/>
    <path :d="curve" fill="none" stroke="currentColor" stroke-width="2.15" stroke-linecap="round"/>
  </svg>
</template>

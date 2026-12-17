<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown, ChevronRight } from '@lucide/vue'
import { change, size, sourceKeys, sources, total, when, type Scope } from './model'
import { report } from './library'
import Mark from './Mark.vue'
import Sparkline from './Sparkline.vue'

defineEmits<{ folders: [], sessions: [scope: Scope] }>()
const period = ref(7)
const samples = computed(() => {
  const r = report.value
  if (!r) return []
  return period.value === 0 ? r.samples.slice(-2) : r.samples.filter(x => x.when >= r.when - period.value * 86400)
})
const rows = computed(() => sourceKeys.map(key => {
  const trend = samples.value.map(x => x.sizes[key])
  const amount = report.value?.sizes[key] ?? 0
  const growth = trend.length > 1 ? amount - trend[0] : undefined
  return { ...sources[key], key, amount, trend, growth }
}).sort((a, b) => (b.growth ?? b.amount) - (a.growth ?? a.amount)))
</script>

<template>
  <section v-if="report" class="source-summary" aria-label="Agent 数据增长">
    <div class="section-heading">
      <h2>已扫描 <span>{{ size(total(report.sizes)) }}</span></h2>
      <label v-if="report.complete && report.samples.length > 1" class="select-glass">
        <select v-model.number="period" aria-label="对比范围">
          <option :value="7">近 7 天</option>
          <option :value="3">近 3 天</option>
          <option :value="0">上次扫描</option>
        </select><ChevronDown :size="13"/>
      </label>
    </div>
    <p class="baseline secondary">
      <template v-if="!report.complete">部分目录未读，本次不比较增长</template>
      <template v-else-if="samples.length < 2">已建立基线，等待相同范围的下次扫描</template>
      <template v-else>与 {{ when(samples[0].when, true) }} 比较 · {{ samples.length }} 次完整扫描</template>
    </p>
    <div class="source-line col-labels" aria-hidden="true">
      <span>来源</span><span>变化趋势</span><span>净增长</span><span>占用空间</span>
    </div>
    <button v-for="row in rows" :key="row.key" class="source-line source-row"
      :disabled="!report" @click="row.key === 'shared' ? $emit('folders') : $emit('sessions', row.key)">
      <span class="with-mark">
        <Mark :kind="row.key"/>
        <span class="name">{{ row.key === 'shared' ? '其他已扫描' : row.label }}
          <small>{{ row.key === 'shared' ? '应用缓存、自选目录与硬链接' : report.counts[row.key] + ' 个会话' }}</small>
        </span>
      </span>
      <Sparkline v-if="row.trend.length > 1" :trend="row.trend" :color="row.color"/>
      <span v-else class="secondary">—</span>
      <span class="change">{{ row.growth !== undefined ? change(row.growth) : '—' }}</span>
      <b>{{ size(row.amount) }}</b><ChevronRight class="chevron" :size="15"/>
    </button>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown, ChevronRight } from '@lucide/vue'
import { agentTotal, available, capacity, categories, size, sourcesSummary, type Category, type Source } from './model'
import Mark from './Mark.vue'
import StorageRing from './StorageRing.vue'
import Sparkline from './Sparkline.vue'

defineEmits<{ disk: [category: Category], sessions: [source: Source] }>()
const period = ref(7)
const highlighted = ref<Category>()
const rows = computed(() => sourcesSummary.map(source => {
  const trend = source.trend.slice(-period.value - 1)
  return { ...source, trend, growth: source.amount - trend[0] }
}).sort((a, b) => b.growth - a.growth))
</script>

<template>
  <div class="overview">
    <section class="volume" aria-label="磁盘空间分布">
      <StorageRing :highlight="highlighted" @choose="$emit('disk', $event)"/>
      <div class="volume-info">
        <button class="drive" @click="$emit('disk', 'agents')">
          <Mark kind="drive"/>
          <span>Macintosh HD</span>
          <ChevronRight :size="16"/>
        </button>
        <p class="capacity"><strong>{{ size(available) }}</strong> 可用，共 {{ size(capacity) }}</p>
        <div class="legend">
          <button v-for="part in categories" :key="part.id" @mouseenter="highlighted = part.id"
            @focus="highlighted = part.id" @mouseleave="highlighted = undefined" @blur="highlighted = undefined"
            @click="$emit('disk', part.id)">
            <i class="dot" :style="{ background: 'var(--'+part.color+')' }"></i>
            <span>{{ part.label }}</span><strong>{{ size(part.amount) }}</strong>
          </button>
        </div>
      </div>
    </section>
    <section class="source-summary" aria-label="Agent 数据增长">
      <div class="section-heading">
        <h2>Agent 数据 <span>{{ size(agentTotal) }}</span></h2>
        <label class="select-glass" aria-label="对比范围">
          <select v-model.number="period" aria-label="对比范围">
            <option :value="7">近 7 天</option>
            <option :value="3">近 3 天</option>
          </select><ChevronDown :size="13"/>
        </label>
      </div>
      <div class="source-line col-labels" aria-hidden="true">
        <span>来源</span><span>变化趋势</span><span>净增长</span><span>占用空间</span>
      </div>
      <button v-for="row in rows" :key="row.key" class="source-line source-row"
        @click="$emit('sessions', row.key)">
        <span class="with-mark">
          <Mark :kind="row.key"/>
          <span class="name">{{ row.label }}
            <small>{{ row.key === 'shared' ? '只计入一次' : row.rows.length + ' 个会话' }}</small>
          </span>
        </span>
        <Sparkline :trend="row.trend" :color="row.color"/>
        <span class="change" :class="{ stable: row.growth === 0 }">{{ row.growth > 0 ? '+' : '' }}{{ size(row.growth) }}</span>
        <b>{{ size(row.amount) }}</b><ChevronRight class="chevron" :size="15"/>
      </button>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowDown, ArrowUp, ChevronRight, LockKeyhole } from '@lucide/vue'
import { available, capacity, categories, size, sourcesSummary, used, type Category, type Source } from './model'
import Mark from './Mark.vue'

const selected = defineModel<Category>({ required: true })
defineEmits<{ sessions: [source: Source] }>()
const descending = ref(true)
const rows = computed(() => [...categories].sort((a, b) => (b.amount - a.amount) * (descending.value ? 1 : -1)))
const detail = computed(() => categories.find(item => item.id === selected.value)!)
</script>

<template>
  <section class="disk-view">
    <div class="section-heading"><h2 class="with-mark"><Mark kind="drive"/>Macintosh HD</h2>
      <span class="secondary">{{ size(available) }} 可用</span>
    </div>
    <div class="stack" aria-hidden="true">
      <span v-for="part in categories" :key="part.id"
        :style="{ width: part.amount / capacity * 100 + '%', background: 'var(--'+part.color+')' }"/>
    </div>
    <div class="section-heading small-heading"><span>已使用 {{ size(used) }}，共 {{ size(capacity) }}</span>
      <button class="link-button" @click="descending = !descending">
        按大小<component :is="descending ? ArrowDown : ArrowUp" :size="14"/>
      </button>
    </div>
    <div class="disk-list">
      <button v-for="part in rows" :key="part.id" class="disk-row" :aria-pressed="part.id === selected"
        @click="selected = part.id">
        <i class="dot" :style="{ background: 'var(--'+part.color+')' }"></i>
        <span>{{ part.label }}</span><small>{{ (part.amount / capacity * 100).toFixed(1) }}%</small>
        <b>{{ size(part.amount) }}</b>
      </button>
    </div>
    <div class="subsection" aria-live="polite">
      <h3>{{ detail.label }}</h3>
      <p class="secondary">{{ detail.info }}</p>
      <template v-if="selected === 'agents'">
        <button v-for="item in sourcesSummary" :key="item.key" class="file-row" @click="$emit('sessions', item.key)">
          <Mark :kind="item.key"/><span>{{ item.label }}</span>
          <b>{{ size(item.amount) }}</b><ChevronRight class="chevron" :size="15"/>
        </button>
      </template>
      <p v-else class="quiet-note"><LockKeyhole :size="15"/>示例仅展示此类的汇总，文件保持原位。</p>
    </div>
  </section>
</template>

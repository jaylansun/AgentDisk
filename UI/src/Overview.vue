<script setup lang="ts">
import { computed } from 'vue'
import { ChevronRight, CircleCheck, Sparkles } from '@lucide/vue'
import { distribution, size, type Amount, type Scope } from './model'
import { cleaning, last, moving, progress, report, volume } from './library'
import { desktop } from './native'
import StorageRing from './StorageRing.vue'

defineProps<{ safe?: Amount, enabled: boolean, glass: boolean }>()
const emit = defineEmits<{ disk: [source: Scope], clean: [] }>()
const parts = computed(() => distribution(volume.value, report.value ?? last.value))
function inspect(key: string) {
  if (report.value && !moving.value) emit('disk', key === 'codex' || key === 'claude' ? key : 'all')
}
</script>

<template>
  <section class="overview" aria-label="清理概览">
    <StorageRing v-if="volume" :glass="glass" :distribution="parts" :capacity="volume.total"
      :used="volume.total - volume.free" @choose="inspect"/>
    <div class="overview-stats">
      <p v-if="cleaning" class="summary-title" role="status">清理中 {{ cleaning.done }} / {{ cleaning.count }}</p>
      <p v-else-if="safe?.count" class="summary-title" title="按扫描时占用估算，清理时跳过占用或已变化的文件"><strong>{{ size(safe.amount) }}</strong> 可安全清理</p>
      <p v-else-if="safe" class="summary-title">暂无可安全清理的缓存</p>
      <p v-else class="summary-title">{{ progress ? '正在检查缓存' : '检查磁盘空间' }}</p>
      <p class="safety-note" v-if="safe?.count || cleaning">仅将闲置的可重建缓存移入废纸篓</p>
      <p class="safety-note" v-else-if="safe">其他文件不会自动清理</p>
      <button v-if="volume" class="capacity" :disabled="!report || moving" @click="inspect('all')">
        <span>启动磁盘 · {{ size(volume.free) }} 可用，共 {{ size(volume.total) }}</span>
        <ChevronRight v-if="report" :size="14"/>
      </button>
    </div>
    <div class="quick-slot">
      <div v-if="cleaning" class="quick-state" role="status">
        <progress :max="cleaning.count" :value="cleaning.done || undefined" aria-label="安全清理进度"/>
      </div>
      <span v-else-if="safe && !safe.count" class="quick-state"><CircleCheck :size="18"/>已检查</span>
      <!-- The desktop uses an AppKit button here. Only that control can authorize a move. -->
      <button v-else-if="!desktop || !enabled" class="pill primary quick-clean" :disabled="!enabled"
        @click="emit('clean')"><Sparkles :size="17"/>一键清理</button>
    </div>
  </section>
</template>

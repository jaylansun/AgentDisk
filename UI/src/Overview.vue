<script setup lang="ts">
import { computed } from 'vue'
import { ChevronRight, ScanLine } from '@lucide/vue'
import { distribution, size, type Scope } from './model'
import { last, progress, report, scan, volume } from './library'
import StorageRing from './StorageRing.vue'

defineProps<{ amount?: number, suggested?: number }>()
const emit = defineEmits<{ disk: [source: Scope] }>()
const parts = computed(() => distribution(volume.value, report.value ?? last.value))
function inspect(key: string) {
  if (report.value) emit('disk', key === 'codex' || key === 'claude' ? key : 'all')
}
</script>

<template>
  <section class="overview" aria-label="清理概览">
    <StorageRing v-if="volume" :distribution="parts" :capacity="volume.total"
      :used="volume.total - volume.free" @choose="inspect"/>
    <div class="overview-stats">
      <p v-if="progress" class="summary-title">正在扫描</p>
      <p v-else-if="!report" class="summary-title">检查磁盘空间</p>
      <p v-else-if="amount === undefined" class="summary-title">正在整理清单</p>
      <p v-else-if="suggested" class="summary-title"><strong>{{ size(suggested) }}</strong> 建议清理</p>
      <p v-else-if="amount" class="summary-title"><strong>{{ size(amount) }}</strong> 需确认</p>
      <p v-else class="summary-title">暂无可清理项</p>
      <button v-if="volume" class="capacity" :disabled="!report" @click="inspect('all')">
        <span>启动磁盘 · {{ size(volume.free) }} 可用，共 {{ size(volume.total) }}</span>
        <ChevronRight v-if="report" :size="14"/>
      </button>
      <p v-else class="secondary">正在读取磁盘容量</p>
    </div>
    <slot/>
  </section>
  <div v-if="!report" class="empty startup">
    <template v-if="progress">
      <progress aria-label="扫描进度"/>
      <p>{{ progress.label }} · {{ progress.files.toLocaleString() }} 个文件 · {{ size(progress.bytes) }}</p>
      <p class="secondary">只读扫描，完成后可在这里选择清理项。</p>
    </template>
    <button v-else class="pill primary" @click="scan()"><ScanLine :size="16"/>扫描本机 Agent 目录</button>
  </div>
</template>

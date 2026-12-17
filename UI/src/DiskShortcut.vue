<script setup lang="ts">
import { ChevronRight, HardDrive, ScanLine } from '@lucide/vue'
import { comparing, diskProgress, diskQueued, diskReport, moving, preparing, scanning, summarizing } from './library'
import { size } from './model'
import { topics, type DiskLanding } from './volume'

defineProps<{ compact?: boolean, disabled?: boolean }>()
const emit = defineEmits<{ open: [target: DiskLanding] }>()
</script>

<template>
  <section class="volume-shortcut" aria-label="整盘管理">
    <div class="volume-invite">
      <span class="volume-icon"><HardDrive :size="21"/></span>
      <div>
        <h3>{{ diskProgress && !diskQueued ? '正在扫描整个磁盘' : '整盘空间管理' }}</h3>
        <span v-if="diskQueued">快速扫描结束后将自动开始整盘扫描</span>
        <span v-else-if="diskProgress">{{ diskProgress.files.toLocaleString() }} 个文件 · {{ size(diskProgress.bytes) }}</span>
        <span v-else-if="diskReport">{{ diskReport.complete ? '已归类' : '部分已读' }} {{ size(diskReport.amount) }} · {{ diskReport.topics.length }} 类文件可核对</span>
        <span v-else>查看下载、文稿、应用缓存和系统占用</span>
      </div>
      <button class="inspect-button" :disabled="moving || disabled || preparing || !!comparing || !!summarizing"
        @click="emit('open', 'usage')">
        <ScanLine v-if="!diskReport && !diskProgress" :size="15"/>
        {{ diskProgress ? '查看进度' : diskReport ? '查看整盘' : '扫描整个磁盘' }}
        <ChevronRight v-if="diskReport || diskProgress" :size="14"/>
      </button>
    </div>
    <div class="volume-shortcuts" v-if="!compact && diskReport?.topics.length && !scanning">
      <button v-for="row in diskReport.topics.slice(0,3)" :key="row.id"
        :disabled="moving || disabled" @click="emit('open', row.id)">
        <i :style="{ background: topics[row.id].tone }"/>{{ topics[row.id].title }} <b>{{ size(row.amount) }}</b>
      </button>
    </div>
  </section>
</template>

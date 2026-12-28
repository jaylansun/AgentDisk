<script setup lang="ts">
import { computed } from 'vue'
import { CircleCheck, CircleAlert, X } from '@lucide/vue'
import { change, size, type MoveOutcome } from './model'

const props = defineProps<{ result: MoveOutcome }>()
defineEmits<{ history: [], dismiss: [] }>()
const exceptions = computed(() => {
  const r = props.result
  return [r.skipped && `跳过 ${r.skipped} 项`, r.failed && `失败 ${r.failed} 项`,
    r.pending && `待核对 ${r.pending} 项`].filter(Boolean).join('，')
})
</script>

<template>
  <section class="cleanup-result" role="status" :class="{ partial: exceptions }">
    <CircleAlert v-if="exceptions" :size="20"/><CircleCheck v-else :size="20"/>
    <div>
      <strong v-if="result.moved">已移入废纸篓 {{ result.moved }} 项 · {{ size(result.amount) }}</strong>
      <strong v-else>没有确认移入废纸篓的项目</strong>
      <p v-if="result.freeDelta != null">操作前后可用空间变化 {{ change(result.freeDelta) }}，含其他程序读写的影响。</p>
      <p v-if="exceptions">{{ exceptions }}。可在「操作记录」查看原因，稍后快速扫描可重新核对。</p>
      <p v-else>废纸篓未清空，磁盘可用空间可能暂时不变。</p>
    </div>
    <button class="link-button" @click="$emit('history')">查看记录</button>
    <button class="close" aria-label="关闭清理结果" @click="$emit('dismiss')"><X :size="15"/></button>
  </section>
</template>

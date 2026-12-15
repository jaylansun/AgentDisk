<script setup lang="ts">
import { ChevronLeft, ChevronRight } from '@lucide/vue'
withDefaults(defineProps<{ offset: number, more: boolean, length: number, step?: number }>(), { step: 50 })
defineEmits<{ load: [offset: number] }>()
</script>

<template>
  <div v-if="offset || more" class="pager">
    <button aria-label="上一页" class="link-button" :disabled="!offset" @click="$emit('load', offset - step)">
      <ChevronLeft :size="15"/>
    </button>
    <span>{{ offset + 1 }} – {{ offset + length }}</span>
    <button aria-label="下一页" class="link-button" :disabled="!more" @click="$emit('load', offset + step)">
      <ChevronRight :size="15"/>
    </button>
  </div>
</template>

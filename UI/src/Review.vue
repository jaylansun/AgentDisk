<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronRight, ShieldCheck } from '@lucide/vue'
import type { Session } from './model'
import { size } from './model'
import Mark from './Mark.vue'

const props = defineProps<{ candidates: Session[] }>()
const emit = defineEmits<{ reviewed: [summary: string] }>()
const checked = ref<string[]>([])
const reviewing = ref(false)
const rows = computed(() => props.candidates.filter(s => checked.value.includes(s.id)))
const selectedSize = computed(() => size(rows.value.reduce((n, s) => n + s.sizes[3], 0)))
function finish() {
  if (!rows.value.length) return
  emit('reviewed', rows.value.length + ' 项 · ' + selectedSize.value)
  checked.value = []
  reviewing.value = false
}
</script>

<template>
  <section class="review-view">
    <h2>{{ reviewing ? '核对所选项目' : '可审查的缓存与日志' }}</h2>
    <p class="secondary">{{ reviewing ? '仅记录本次演练，不会移动文件。' : '示例演练。已排除会话原文、代码、交付成果和保留项。' }}</p>
    <div class="review-list">
      <label v-for="s in reviewing ? rows : candidates" :key="s.id" class="plan-item">
        <input v-if="!reviewing" v-model="checked" type="checkbox" :value="s.id" :aria-label="s.candidate?.name">
        <Mark :kind="s.source"/>
        <span><b>{{ s.candidate?.name }}</b><small>{{ s.name }} · {{ s.candidate?.path }}</small>
          <small v-if="reviewing">{{ s.candidate?.impact }}</small>
        </span>
        <b>{{ size(s.sizes[3]) }}</b>
      </label>
      <div v-if="!candidates.length" class="empty"><ShieldCheck/>已保留所有候选项</div>
    </div>
    <div v-if="candidates.length" class="review-buttons">
      <span aria-live="polite">已选 {{ rows.length }} 项 · {{ selectedSize }}</span>
      <template v-if="reviewing">
        <button class="pill neutral" @click="reviewing = false">返回修改</button>
        <button class="pill primary" @click="finish">完成演练</button>
      </template>
      <button v-else class="pill primary" :disabled="!rows.length" @click="reviewing = true">预览所选<ChevronRight :size="14"/></button>
    </div>
  </section>
</template>

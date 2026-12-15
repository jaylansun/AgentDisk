<script setup lang="ts">
import { ref, watch } from 'vue'
import { BrushCleaning, FolderClock, ShieldCheck, Sparkles } from '@lucide/vue'
import { size, type Candidate, type CleanupTab, type Scope } from './model'
import { eligible, moving, scanning, usePage } from './library'
import AgentAdvice from './AgentAdvice.vue'
import Checklist from './Checklist.vue'
import OldTasks from './OldTasks.vue'
import Pager from './Pager.vue'

const props = defineProps<{ source: Scope }>()
const tab = defineModel<CleanupTab>('tab', { required: true })
defineEmits<{ reviewed: [] }>()
const source = ref(props.source)
watch(() => props.source, value => { source.value = value })
const days = ref(30)
const { data, offset, busy, load } = usePage<Candidate>('candidates', () => tab.value === 'files'
  ? { days: days.value, source: source.value } : undefined)
</script>

<template>
  <section class="review-view">
    <div class="tab-group cleanup-tabs" aria-label="清理方式">
      <button :aria-pressed="tab === 'files'" :disabled="moving" @click="tab = 'files'">
        <BrushCleaning :size="15"/>缓存与日志
      </button>
      <button aria-label="旧任务" :aria-pressed="tab === 'tasks'" :disabled="moving" @click="tab = 'tasks'">
        <FolderClock :size="15"/>旧任务 <small v-if="eligible.tasks && tab !== 'tasks'">{{ size(eligible.tasks) }}</small>
      </button>
      <button :aria-pressed="tab === 'agent'" :disabled="moving" @click="tab = 'agent'">
        <Sparkles :size="15"/>Agent 建议
      </button>
    </div>
    <OldTasks v-if="tab === 'tasks'" @reviewed="$emit('reviewed')"/>
    <AgentAdvice v-else-if="tab === 'agent'" @review="tab = $event"/>
    <Checklist v-else :key="[source, days, offset].join('-')" :items="data.rows" :days="days" :source="source"
      :busy="busy" @reviewed="$emit('reviewed')">
      <div class="section-heading review-heading">
        <h2>可审查 {{ size(data.amount) }}<span>{{ data.count ?? 0 }} 项</span></h2>
        <div class="inline-actions">
          <select v-model="source" aria-label="清理来源" :disabled="scanning || moving">
            <option value="all">全部来源</option><option value="codex">Codex</option><option value="claude">Claude Code</option>
          </select>
          <select v-model.number="days" aria-label="文件时间" :disabled="scanning || moving">
            <option v-for="n in [1, 7, 30, 90]" :key="n" :value="n">{{ n }} 天前</option>
          </select>
        </div>
      </div>
      <p class="secondary">仅列出至少 {{ days }} 天未修改的已识别缓存与历史日志。会话、配置和保留项不参与清理。</p>
      <template #empty>
        <div v-if="!busy" class="empty">
          <ShieldCheck/>没有符合条件的清理项
          <p class="secondary">当前来源没有 {{ days }} 天前的可选文件。会话记录始终保留。</p>
          <button v-if="data.shorterCount" class="link-button" @click="days = 1">
            查看 1 天前的 {{ data.shorterCount }} 项 · {{ size(data.shorterAmount) }}
          </button>
          <button v-if="source !== 'claude'" class="pill neutral" @click="tab = 'tasks'">查看 Codex 旧任务</button>
        </div>
        <p v-else class="secondary">正在核对缓存和日志…</p>
      </template>
      <template #pager>
        <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="load"/>
        <p v-if="data.rows.length" class="secondary">仅处理本页勾选项，移入废纸篓前会重新检查文件是否被占用。</p>
      </template>
    </Checklist>
  </section>
</template>

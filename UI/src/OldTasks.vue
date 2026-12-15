<script setup lang="ts">
import { ref, watch } from 'vue'
import { ChevronRight, FolderClock, FolderSearch } from '@lucide/vue'
import { size, when, type OldTask } from './model'
import { moving, reveal, scanning, useInspection, usePage } from './library'
import Checklist from './Checklist.vue'
import Pager from './Pager.vue'

defineEmits<{ reviewed: [] }>()
const days = ref(7)
const { data, offset, busy, load } = usePage<OldTask>('tasks', () => ({ days: days.value }))
const { expanded, inspecting, detail, inspect, reset } = useInspection()
watch([days, offset, scanning], reset)
</script>

<template>
  <section class="old-tasks">
    <div class="section-heading review-heading">
      <h2>Codex 旧任务<span>{{ data.count ?? 0 }} 项 · {{ size(data.amount) }}</span></h2>
      <select v-model.number="days" aria-label="任务时间" :disabled="scanning || moving || inspecting">
        <option v-for="n in [7, 30, 90]" :key="n" :value="n">{{ n }} 天前</option>
      </select>
    </div>
    <p class="secondary">按 work 和 tmp 占用排序。展开后逐项核对，outputs 和其他同级目录始终保留。
      <span v-if="data.recentCount">另有 {{ data.recentCount }} 个近期任务的工作目录占 {{ size(data.recent) }}，已排除。</span>
    </p>
    <article v-for="task in data.rows" :key="task.id" class="task-row">
      <div class="entry">
        <button class="file-row" :aria-expanded="expanded === task.id" :disabled="busy || moving || inspecting || scanning"
          @click="expanded === task.id ? reset() : inspect(task.id, days)">
          <ChevronRight class="disclosure" :size="15"/><FolderClock :size="19"/>
          <span>{{ task.name }}<small>{{ task.date }} · 最近写入 {{ when(task.modified) }} · 保留 outputs {{ size(task.kept) }}</small></span>
          <b>{{ size(task.amount) }}<small>{{ task.files.toLocaleString() }} 个文件</small></b>
        </button>
        <button class="finder" title="在 Finder 中查看任务" aria-label="在 Finder 中查看任务"
          @click="reveal(task.id)"><FolderSearch :size="16"/></button>
      </div>
      <div v-if="expanded === task.id" class="expanded-task">
        <p v-if="inspecting" class="secondary" role="status">正在核对目录内容…</p>
        <Checklist v-if="detail" :key="detail.token" :inspection="detail" :items="detail.rows" @reviewed="$emit('reviewed')">
          <p class="secondary">只勾选已备份或确认不再需要的目录。可先在 Finder 检查完整内容。</p>
        </Checklist>
      </div>
    </article>
    <div v-if="!busy && !data.rows.length" class="empty"><FolderClock/>暂无符合时间条件的旧任务
      <p class="secondary">只识别带日期和独立 outputs 目录的 Codex 任务。</p>
    </div>
    <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="load"/>
  </section>
</template>

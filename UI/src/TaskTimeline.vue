<script setup lang="ts">
import { ref } from 'vue'
import { ArrowLeft, Bookmark, BookmarkCheck, FolderSearch } from '@lucide/vue'
import { size, when, type Eligible, type OldTask } from './model'
import { call, moving, reveal, scanning, snapshot, updateEligible, usePage } from './library'
import { composition } from './insights'
import Pager from './Pager.vue'

const emit = defineEmits<{ back: [], review: [] }>()
const { data, offset, busy, load } = usePage<OldTask>('timeline', () => ({}))
const saving = ref(false)
async function pin(task: OldTask) {
  if (saving.value || scanning.value || moving.value) return
  const id = snapshot.value
  saving.value = true
  const result = await call<Eligible>('pinTask', { snapshot: id, id: task.id, saved: !task.pinned })
  if (result && snapshot.value === id && !scanning.value) {
    updateEligible(result)
    await load(offset.value)
  }
  saving.value = false
}
</script>

<template>
  <section aria-label="任务占用" class="task-timeline">
    <div class="subhead">
      <button class="link-button" @click="emit('back')"><ArrowLeft :size="15"/>返回</button>
      <h3>任务占用 · {{ data.count ?? 0 }}</h3>
      <button class="link-button" :disabled="saving || busy || scanning" @click="emit('review')">核对旧任务</button>
    </div>
    <p class="context-note">仅列有独立 outputs 的任务，按 work 和 tmp 占用排序。标为保留后，该任务不会再进入清理清单。</p>
    <p v-if="!busy && !data.rows.length" class="empty">没有符合条件的任务</p>
    <article class="timeline-task" v-for="task in data.rows" :key="task.id">
      <div>
        <h3 class="truncate" :title="task.name">{{ task.name }}</h3>
        <small>{{ when(task.modified, true) }} 写入 ·
          {{ task.pinned ? '已保留' : task.recent ? '近期使用' : task.files ? '可展开核对' : '已保护' }}</small>
        <p v-if="composition(task.composition)">{{ composition(task.composition) }}</p>
        <p>{{ task.kept ? '另有交付物 ' + size(task.kept) : 'outputs 为空，需检查工作文件是否是唯一副本' }}</p>
      </div>
      <b>{{ size(task.amount + task.held) }}</b>
      <button class="inspect-button" :disabled="saving || busy || moving || scanning" :aria-pressed="task.pinned"
        :aria-label="(task.pinned ? '取消保留 ' : '保留任务 ') + task.name" @click="pin(task)">
        <component :is="task.pinned ? BookmarkCheck : Bookmark" :size="14"/>{{ task.pinned ? '已保留' : '保留' }}
      </button>
      <button class="finder" :aria-label="'在 Finder 中查看 ' + task.name" @click="reveal(task.id)">
        <FolderSearch :size="16"/>
      </button>
    </article>
    <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="load"/>
  </section>
</template>

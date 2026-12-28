<script setup lang="ts">
import { ref, watch } from 'vue'
import { ArrowLeft, Bookmark, BookmarkCheck, FolderSearch } from '@lucide/vue'
import { size, when, type Eligible, type OldTask, type MoveOutcome } from './model'
import { call, eligible, moving, reveal, scanning, snapshot, updateEligible, useInspection, usePage } from './library'
import { composition } from './insights'
import Pager from './Pager.vue'
import Checklist from './Checklist.vue'

const props = defineProps<{ managed?: boolean, focus?: string }>()
const emit = defineEmits<{ back: [], review: [], frames: [], reviewed: [result: MoveOutcome] }>()
const { expanded, inspect, inspecting, detail, reset } = useInspection()
const { data, offset, busy, load } = usePage<OldTask>('timeline', () => ({ focus: props.focus || '' }))
const saving = ref(false)
watch([scanning, offset, () => props.focus], reset)
async function pin(task: OldTask) {
  if (saving.value || scanning.value || moving.value) return
  const id = snapshot.value
  saving.value = true
  reset()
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
      <button v-if="!managed" class="link-button" @click="emit('back')"><ArrowLeft :size="15"/>返回</button>
      <h3>任务占用 · {{ data.count ?? 0 }}</h3>
      <button v-if="!managed" class="link-button" :disabled="saving || busy || scanning" @click="emit('review')">核对旧任务</button>
      <button v-else-if="eligible.insights?.pictures.frames.reviewable" class="link-button"
        :disabled="saving || busy || scanning || moving" @click="emit('frames')">逐组核对连续图片</button>
    </div>
    <p class="context-note">仅列有独立 outputs 的任务，按 work 和 tmp 占用排序。标为保留后，该任务不会再进入清理清单。</p>
    <p v-if="!busy && !data.rows.length && data.location" class="project-empty">
      该目录未识别到独立的工作文件和交付目录，已保留。
      <button class="link-button" @click="reveal(data.location)">在 Finder 中查看</button>
    </p>
    <p v-else-if="!busy && !data.rows.length" class="empty">没有符合条件的任务</p>
    <template v-for="task in data.rows" :key="task.id">
    <article class="timeline-task">
      <div>
        <h3 class="truncate" :title="task.name">{{ task.name }}</h3>
        <small>{{ when(task.modified, true) }} 写入 ·
          {{ task.pinned ? '已保留' : task.recent ? '近期使用' : task.files ? '可展开核对' : '已保护' }}</small>
        <p v-if="composition(task.composition)">{{ composition(task.composition) }}</p>
        <p>{{ task.kept ? '另有交付物 ' + size(task.kept) : 'outputs 为空，需检查工作文件是否是唯一副本' }}</p>
        <button v-if="managed && !task.pinned && !task.recent && task.files" class="link-button task-action"
          :disabled="saving || busy || scanning || moving || inspecting" :aria-expanded="expanded === task.id"
          @click="expanded === task.id ? reset() : inspect(task.id, 'inspectTask')">
          {{ expanded === task.id ? '收起清单' : '核对工作文件' }}
        </button>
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
    <template v-if="expanded === task.id">
      <p v-if="inspecting" role="status" class="context-note">正在核对工作文件…</p>
      <Checklist v-if="detail" :key="detail.token" :items="detail.rows" :inspection="detail" @reviewed="emit('reviewed', $event)">
        <p class="context-note">仅在确认任务已完成时手选。工作目录可能含源码、原始素材和唯一副本，移走后可能无法继续任务。</p>
      </Checklist>
    </template>
    </template>
    <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="load"/>
  </section>
</template>

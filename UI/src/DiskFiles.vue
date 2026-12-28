<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowDown, ArrowLeft, ArrowUp, ChevronDown, ChevronRight, File, Folder, FolderSearch, LockKeyhole, Trash2 } from '@lucide/vue'
import { call, diskMoving, diskReport as disk, moveDisk, moving, quick, report, scanning, usePage } from './library'
import { size, when, type Amount, type DiskCategory, type DiskEntry, type DiskTopic, type MoveOutcome } from './model'
import { categories, grouped, topics } from './volume'
import Pager from './Pager.vue'

const props = defineProps<{
  topic: DiskTopic | '', category: DiskCategory | '', folders: boolean,
  reading?: Amount & { selectable?: number },
}>()
const emit = defineEmits<{ back: [], complete: [outcome: MoveOutcome], agent: [], apps: [], safe: [] }>()
const parent = ref('')
const group = ref<DiskEntry>()
const descending = ref(true)
const minimum = ref(0)
const selectable = ref(false)
const list = ref<HTMLElement>()
const selection = ref(new Map<string, DiskEntry>())
const amount = computed(() => Array.from(selection.value.values()).reduce((sum, r) => sum + r.amount, 0))
const showGroups = computed(() => grouped(props.topic) && !group.value)
const selectedGroup = computed(() => group.value?.group ?? '')
const title = computed(() => props.category ? categories[props.category].title : props.topic ? topics[props.topic].title : '')
const groups = usePage<DiskEntry>('diskGroups', () => showGroups.value ? { topic: props.topic } : undefined)
const files = usePage<DiskEntry>('diskItems', () => showGroups.value ? undefined : {
  topic: props.topic, category: props.category, group: selectedGroup.value, folders: props.folders,
  parent: parent.value, descending: descending.value, minimum: minimum.value, selectable: selectable.value,
})
const active = computed(() => showGroups.value ? groups : files)
const data = computed(() => active.value.data.value)
const disabled = computed(() => active.value.busy.value || moving.value || scanning.value)
const limit = computed(() => disk.value?.batchLimit ?? 0)
const groupCount = computed(() => Math.min(group.value?.files ?? 0, limit.value))
const current = computed(() => data.value.crumbs?.at(-1))
const note = computed(() => {
  if (props.topic) return topics[props.topic].note
  if (props.category === 'apps') return '应用包内部文件受保护，请在「应用管理」中核对关联数据。'
  if (props.category === 'agent') return '保留会话、任务和交付物。请在专项清理中按用途核对。'
  if (props.category === 'cache' && quick.value?.shared) return '已识别的可重建缓存可单独核对，其他应用缓存需手选。'
  if (props.category === 'trash') return '已在废纸篓中。请在 Finder 核对，清空后才可能释放空间。'
  if (props.category && !props.reading?.selectable) return '此类别仅供查看，可在 Finder 定位文件。'
  return ''
})
watch([parent, minimum, selectable, selectedGroup, () => disk.value?.snapshot], () => selection.value.clear())
watch(data, () => list.value?.scrollTo(0, 0))

function toggle(row: DiskEntry) {
  if (!row.topic || disabled.value) return
  if (!selection.value.delete(row.id) && selection.value.size < 50) selection.value.set(row.id, row)
}
function reveal(row: DiskEntry) {
  void call('revealDisk', { id: row.id, snapshot: disk.value?.snapshot })
}
function enter(row: DiskEntry) {
  if (disabled.value) return
  if (row.group) {
    minimum.value = 0
    descending.value = true
    group.value = row
  } else if (row.folder) parent.value = row.id
  else reveal(row)
}
function back() {
  if (!group.value) return emit('back')
  group.value = undefined
  minimum.value = 0
}
async function submit(batch = false) {
  if (disabled.value || (batch && (!group.value || !props.topic || selection.value.size))) return
  const result = batch
    ? await moveDisk([], selectedGroup.value, props.topic || undefined)
    : await moveDisk([...selection.value.keys()])
  if (!result) return
  selection.value.clear()
  if (group.value) back()
  emit('complete', result)
}
</script>

<template>
  <section class="volume-browser">
    <div v-if="title" class="volume-subhead">
      <button class="link-button" :disabled="moving" @click="back">
        <ArrowLeft :size="15"/>{{ group ? title : category ? '空间分布' : '整盘清理' }}
      </button>
      <strong class="truncate" :title="group?.path">{{ group?.name ?? title }}</strong>
      <b>{{ size(group?.amount ?? reading?.amount) }}</b>
      <button v-if="category === 'agent' && report" class="link-button" @click="$emit('agent')">Agent 专项清理</button>
      <button v-if="category === 'apps' && report" class="link-button" @click="$emit('apps')">应用管理</button>
      <button v-if="category === 'cache' && report && quick?.shared" class="link-button" @click="$emit('safe')">查看可重建缓存</button>
    </div>
    <p v-if="note" class="volume-context">{{ note }}<template v-if="grouped(topic)">只列出至少 24 小时未写入的文件。</template></p>
    <div v-if="!showGroups" class="volume-controls">
      <div v-if="folders" class="crumbs volume-crumbs">
        <button class="link-button" :disabled="disabled" @click="parent = ''">启动磁盘</button>
        <template v-for="crumb in data.crumbs" :key="crumb.id">
          <ChevronRight :size="12"/>
          <button class="link-button truncate" :title="crumb.name" :disabled="disabled"
            @click="parent = crumb.id">{{ crumb.name }}</button>
        </template>
      </div>
      <template v-else>
        <label class="select-glass">
          <select v-model.number="minimum" aria-label="磁盘文件大小" :disabled="moving">
            <option :value="0">全部大小</option>
            <option v-for="n in [1,10,100,500,1024]" :key="n" :value="n">至少 {{ size(n * 1024 * 1024) }}</option>
          </select>
          <ChevronDown :size="13"/>
        </label>
        <label v-if="!topic && (!category || reading?.selectable)">
          <input type="checkbox" v-model="selectable" :disabled="moving">仅可手选
        </label>
        <span v-if="group" class="truncate" :title="group.path">{{ group.path }}</span>
      </template>
      <button class="link-button" :disabled="moving" @click="descending = !descending">
        按大小<component :is="descending ? ArrowDown : ArrowUp" :size="14"/>
      </button>
    </div>
    <p v-if="current" class="volume-context">{{ current.files.toLocaleString() }} 个文件 · 占用 {{ size(current.amount) }}</p>
    <div ref="list" class="entry-list volume-list" :aria-busy="active.busy.value">
      <div v-for="row in data.rows" :key="row.id" class="volume-file" :class="{ marked: selection.has(row.id) }">
        <label v-if="row.topic" class="volume-check">
          <input type="checkbox" :checked="selection.has(row.id)" :aria-label="'选择 ' + row.name"
            :disabled="disabled || (!selection.has(row.id) && selection.size >= 50)" @change="toggle(row)"/>
        </label>
        <span v-else-if="!row.folder" class="volume-check" :title="row.reason"><LockKeyhole :size="14"/></span>
        <button class="volume-main" :disabled="disabled" @click="enter(row)" :title="row.path">
          <component :is="row.folder ? Folder : File" :size="18" :class="{ muted: !row.folder }"/>
          <span class="volume-name truncate">{{ row.name }}
            <small class="truncate" v-if="!folders">{{ row.path }}</small>
            <small v-else-if="row.folder">{{ row.files.toLocaleString() }} 个文件{{ row.partial ? ' · 部分未读' : '' }}</small>
            <small v-else>{{ when(row.modified, true) }} · 逻辑大小 {{ size(row.logical) }}</small>
            <small v-if="row.reason" class="truncate protection">{{ row.reason }}</small>
          </span>
          <span class="volume-number">
            <b>{{ size(row.amount) }}</b>
            <small v-if="row.group">{{ row.files.toLocaleString() }} 个文件</small>
            <small v-else-if="!row.folder && !folders">{{ when(row.modified) }}</small>
          </span>
          <ChevronRight v-if="row.folder" :size="14"/>
        </button>
        <button class="finder" :aria-label="'在 Finder 中显示 ' + row.name" title="在 Finder 中显示"
          :disabled="disabled" @click="reveal(row)"><FolderSearch :size="16"/></button>
      </div>
      <div class="empty" v-if="!data.rows.length">{{ active.busy.value ? '正在读取文件信息…' : '没有符合条件的文件' }}</div>
    </div>
    <Pager :offset="active.offset.value" :length="data.rows.length" :more="data.more"
      @load="active.load($event)"/>
    <div v-if="!showGroups" class="volume-actions">
      <span v-if="diskMoving" role="status">正在处理 {{ diskMoving.done }} / {{ diskMoving.count }} 个文件</span>
      <span v-else-if="moving" role="status">正在核对所选文件…</span>
      <template v-else-if="selection.size">
        <span aria-live="polite">已选 {{ selection.size }} 项 · <b>{{ size(amount) }}</b>{{ selection.size >= 50 ? '（已达上限）' : '' }}</span>
        <button class="link-button" @click="selection.clear()">清空选择</button>
        <button class="pill primary" :disabled="disabled" @click="submit()"><Trash2 :size="15"/>移入废纸篓…</button>
      </template>
      <template v-else-if="group && !minimum && descending">
        <span>{{ group.files > limit ? '按大小处理前 ' + limit + ' 个文件' : '可单选，也可核对本组全部分页' }}</span>
        <button class="pill primary" :disabled="disabled" @click="submit(true)">
          <Trash2 :size="15"/>核对 {{ groupCount.toLocaleString() }} 个文件…
        </button>
      </template>
      <span v-else-if="!category || reading?.selectable">
        {{ folders ? '点目录逐层查看，勾选文件后可移入废纸篓。' : '仅勾选不再需要的文件，确认后移入废纸篓。' }}
      </span>
    </div>
  </section>
</template>

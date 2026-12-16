<script setup lang="ts">
import { ref } from 'vue'
import { ChevronRight, FolderSearch, Image, LockKeyhole } from '@lucide/vue'
import { size, type ComparedFile, type MatchGroup } from './model'
import { reveal, usePage } from './library'
import Pager from './Pager.vue'

const props = defineProps<{ group: MatchGroup, inspection: string, disabled: boolean }>()
const selected = defineModel<ComparedFile[]>({ required: true })
const open = ref(false)
const { data, load, offset, busy } = usePage<ComparedFile>('mediaMembers', () =>
  open.value ? { inspection: props.inspection, group: props.group.index } : undefined)
function toggle(file: ComparedFile, checked: boolean) {
  if (props.disabled || busy.value || !file.target) return
  const items = selected.value.filter(row => row.target !== file.target)
  if (checked && items.length < 50) items.push(file)
  selected.value = items
}
function clear() {
  const hidden = new Set(data.value.rows.map(file => file.id))
  selected.value = selected.value.filter(item => !hidden.has(item.id))
}
function onToggle(event: Event) {
  open.value = (event.currentTarget as HTMLDetailsElement).open
  if (!open.value) clear()
}
function page(start: number) {
  if (props.disabled || busy.value) return
  clear()
  void load(start)
}
</script>

<template>
  <details class="media-group" @toggle="onToggle">
    <summary>
      <ChevronRight :size="14" class="disclosure"/><Image :size="17"/>
      <span class="truncate">{{ group.name }}</span>
      <small>{{ group.count }} 份 · 每份 {{ size(group.size) }}</small>
    </summary>
    <div v-if="open">
      <p v-if="busy" class="secondary" role="status">正在读取比对结果…</p>
      <div v-for="file in data.rows" :key="file.id" class="media-file entry">
        <label>
          <input v-if="file.target" type="checkbox" :disabled="disabled || busy || (selected.length >= 50 && !selected.includes(file))"
            :checked="selected.includes(file)" @change="toggle(file, ($event.target as HTMLInputElement).checked)">
          <LockKeyhole v-else :size="15" aria-label="保留"/>
          <span><b>{{ file.note }}</b><small class="selectable">{{ file.path }}</small></span>
        </label>
        <button class="finder" :aria-label="'在 Finder 中查看 ' + file.path" @click="reveal(file.id)">
          <FolderSearch :size="16"/>
        </button>
      </div>
      <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="page"/>
    </div>
  </details>
</template>

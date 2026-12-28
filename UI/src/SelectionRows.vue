<script setup lang="ts">
import { AppWindow, Folder, FolderSearch, ShieldCheck } from '@lucide/vue'
import { size, when, type Candidate, type Inspection } from './model'
import { call, reveal, snapshot } from './library'
import Mark from './Mark.vue'

const props = defineProps<{
  items: Candidate[], inspection?: Inspection, preview?: Candidate[], disabled?: boolean, atLimit?: boolean,
}>()
const checked = defineModel<string[]>({ required: true })
function label(row: Candidate) {
  if (row.kind === 'work') return row.name === 'tmp' ? '临时文件 (tmp)' : '工作文件 (work)'
  if (row.source) return row.path.split('/').at(-1) || row.name
  return row.name
}
function show(index: number, protectedItem: boolean) {
  void call('revealInspected', {
    snapshot: snapshot.value, inspection: props.inspection?.token, protected: protectedItem, index,
  })
}
</script>

<template>
  <div v-for="s in preview ?? items" :key="s.id" class="plan-item" :class="{ sensitive: s.kind === 'profile' }">
    <label>
      <input v-if="!preview" v-model="checked" type="checkbox" :value="s.id" :aria-label="label(s)"
        :disabled="disabled || (atLimit && !checked.includes(s.id))">
      <Mark v-if="s.source" :kind="s.source"/>
      <AppWindow v-else-if="s.kind === 'app'" :size="20"/>
      <Folder v-else :size="18"/>
      <span><b>{{ label(s) }}</b>
        <small class="selectable" :title="s.path">{{ s.path }}</small>
        <small v-if="s.examples?.length" class="file-examples">包含 {{ s.examples.join('、') }}{{ (s.files ?? 0) > s.examples.length ? ' 等' : '' }}</small>
        <small>{{ s.files != null ? s.files.toLocaleString() + ' 个文件 · ' : '' }}{{ when(s.modified) }}<template
          v-if="inspection && inspection.kind !== 'task'"> · {{ s.impact }}</template></small>
        <small v-if="inspection?.kind === 'task'" class="task-advice">{{ s.impact }}</small>
      </span>
      <span v-if="s.kind === 'profile' || s.kind === 'codexData'" class="risk-label risk-danger">高风险</span>
      <b>{{ size(s.amount) }}</b>
    </label>
    <button type="button" class="finder" title="在 Finder 中显示" :aria-label="'在 Finder 中显示 ' + label(s)"
      @click="inspection ? show(items.findIndex(item => item.id === s.id), false) : reveal(s.id)">
      <FolderSearch :size="15"/>
    </button>
  </div>
  <div v-for="(item, index) in inspection?.protected" :key="item.path" class="protected-item">
    <ShieldCheck :size="15"/><span><b v-if="item.name">{{ item.name }}</b>{{ item.reason }}<small class="selectable">{{ item.path }}</small></span>
    <strong v-if="item.amount != null">{{ size(item.amount) }}</strong>
    <button v-if="item.revealable !== false" type="button" class="finder" aria-label="在 Finder 核对保留项" title="在 Finder 中显示"
      @click="show(index, true)"><FolderSearch :size="15"/></button>
  </div>
</template>

<script setup lang="ts">
import { AppWindow, Folder, FolderSearch, ShieldCheck } from '@lucide/vue'
import { size, when, type Candidate, type Inspection } from './model'
import { call, reveal, snapshot } from './library'
import Mark from './Mark.vue'

const props = defineProps<{
  items: Candidate[], inspection?: Inspection, preview?: Candidate[], disabled?: boolean, atLimit?: boolean,
}>()
const checked = defineModel<string[]>({ required: true })
function show(index: number, protectedItem: boolean) {
  void call('revealInspected', {
    snapshot: snapshot.value, inspection: props.inspection?.token, protected: protectedItem, index,
  })
}
</script>

<template>
  <div v-for="s in preview ?? items" :key="s.id" class="plan-item">
    <label>
      <input v-if="!preview" v-model="checked" type="checkbox" :value="s.id" :aria-label="s.name"
        :disabled="disabled || (atLimit && !checked.includes(s.id))">
      <Mark v-if="s.source" :kind="s.source"/>
      <AppWindow v-else-if="s.kind === 'app'" :size="20"/>
      <Folder v-else :size="18"/>
      <span><b>{{ s.name }}</b><small class="selectable" :title="s.path">{{ s.path }}</small>
        <small v-if="s.examples?.length" class="file-examples">包含 {{ s.examples.join('、') }}{{ (s.files ?? 0) > s.examples.length ? ' 等' : '' }}</small>
        <small>{{ s.files != null ? s.files.toLocaleString() + ' 个文件 · ' : '' }}{{ when(s.modified, true) }} · {{ s.impact }}</small>
      </span>
      <b>{{ size(s.amount) }}</b>
    </label>
    <button type="button" class="finder" title="在 Finder 中显示" :aria-label="'在 Finder 中显示 ' + s.name"
      @click="inspection ? show(items.findIndex(item => item.id === s.id), false) : reveal(s.id)">
      <FolderSearch :size="15"/>
    </button>
  </div>
  <div v-for="(item, index) in inspection?.protected" :key="item.path" class="protected-item">
    <ShieldCheck :size="15"/><span>{{ item.reason }}<small class="selectable">{{ item.path }}</small></span>
    <button type="button" class="finder" aria-label="在 Finder 核对保留项" title="在 Finder 中显示"
      @click="show(index, true)"><FolderSearch :size="15"/></button>
  </div>
</template>

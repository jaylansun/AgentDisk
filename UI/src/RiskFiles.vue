<script setup lang="ts">
import { computed, onBeforeUnmount } from 'vue'
import type { Candidate, CleanupSource } from './model'
import { usePage } from './library'
import FileGroups from './FileGroups.vue'
import Pager from './Pager.vue'

const props = defineProps<{
  source: CleanupSource, level: 'safe' | 'caution', remaining: number, disabled: boolean,
}>()
const rows = defineModel<Candidate[]>({ required: true })
const { data, busy, offset, load } = usePage<Candidate>('candidates', () => ({
  source: props.source, level: props.level,
}))
const ids = computed({
  get: () => rows.value.map(row => row.id),
  set: ids => { rows.value = data.value.rows.filter(row => ids.includes(row.id)) },
})

function changePage(start: number) {
  if (props.disabled || busy.value) return
  rows.value = []
  void load(start)
}
onBeforeUnmount(() => { rows.value = [] })
</script>

<template>
  <div :aria-busy="busy">
    <p v-if="busy" class="secondary" role="status">正在读取明细…</p>
    <p v-else-if="offset || data.more" class="secondary">手动勾选仅限本页，翻页后取消本页选择。</p>
    <FileGroups :key="offset" v-model="ids" :items="data.rows" :disabled="disabled || busy" :remaining="remaining"/>
    <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="changePage"/>
  </div>
</template>

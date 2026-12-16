<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronRight } from '@lucide/vue'
import { size, type Candidate } from './model'
import Mark from './Mark.vue'
import SelectionRows from './SelectionRows.vue'

const props = defineProps<{ items: Candidate[], disabled: boolean, remaining: number }>()
const checked = defineModel<string[]>({ required: true })
const expanded = ref<string[]>([])
const groups = computed(() => {
  const result = new Map<string, Candidate[]>()
  for (const item of props.items) {
    const list = result.get(item.name) ?? []
    list.push(item)
    result.set(item.name, list)
  }
  return [...result.entries()].map(([name, rows]) => ({
    name, rows, source: rows[0].source!, impact: rows[0].impact,
    selected: rows.filter(row => checked.value.includes(row.id)).length,
    amount: rows.reduce((sum, row) => sum + row.amount, 0),
  })).sort((a, b) => b.amount - a.amount)
})
function toggleGroup(rows: Candidate[], selected: number) {
  if (props.disabled) return
  const ids = rows.map(row => row.id)
  const others = checked.value.filter(id => !ids.includes(id))
  if (selected === rows.length || rows.length - selected > props.remaining) checked.value = others
  else checked.value = [...others, ...ids]
}
function toggle(name: string) {
  expanded.value = expanded.value.includes(name) ? expanded.value.filter(n => n !== name) : [...expanded.value, name]
}
</script>

<template>
  <div class="file-choices">
    <template v-for="group in groups" :key="group.name">
      <div class="plan-item file-group">
        <label>
          <input type="checkbox" :aria-label="group.name" :checked="group.selected === group.rows.length"
            :indeterminate="!!group.selected && group.selected < group.rows.length"
            :disabled="disabled || (!group.selected && group.rows.length > remaining)"
            @change="toggleGroup(group.rows, group.selected)">
          <Mark :kind="group.source"/>
          <span><b>{{ group.name }}</b>
            <small>{{ group.selected ? '已选 ' + group.selected + ' / ' : '' }}{{ group.rows.length }} 项 · {{ group.impact }}</small>
          </span>
          <b>{{ size(group.amount) }}</b>
        </label>
        <button :aria-expanded="expanded.includes(group.name)" class="finder" :aria-label="'查看明细 ' + group.name"
          @click="toggle(group.name)"><ChevronRight :size="16" class="disclosure"/></button>
      </div>
      <div v-if="expanded.includes(group.name)" class="file-children">
        <SelectionRows v-model="checked" :items="group.rows" :preview="group.rows.length === 1 ? group.rows : undefined"
          :disabled="disabled" :at-limit="remaining <= 0"/>
      </div>
    </template>
  </div>
</template>

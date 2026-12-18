<script setup lang="ts">
import { ref, shallowRef } from 'vue'
import { size, type Receipt } from './model'
import { call, type Results } from './library'
import Pager from './Pager.vue'

const props = defineProps<{
  op: number, items: Receipt[], more: boolean, states: Record<Receipt['status'], string>,
}>()
const page = shallowRef<Results<Receipt>>()
const offset = ref(0)
const busy = ref(false)
async function load(start: number) {
  if (busy.value) return
  busy.value = true
  const result = await call<Results<Receipt>>('receipts', { op: props.op, offset: start })
  busy.value = false
  if (result) {
    offset.value = start
    page.value = result
  }
}
</script>

<template>
  <div v-for="row in page?.rows ?? items" :key="row.original" class="receipt selectable">
    <span>{{ states[row.status] }}</span><span>{{ row.reason }}</span><b>{{ size(row.amount) }}</b>
    <small>{{ row.original }}</small><small v-if="row.destination">→ {{ row.destination }}</small>
  </div>
  <Pager :offset="offset" :length="page?.rows.length ?? items.length" :more="page?.more ?? more" @load="load"/>
</template>

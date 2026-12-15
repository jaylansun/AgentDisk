<script setup lang="ts">
import { Search } from '@lucide/vue'

const query = defineModel<string>({ required: true })
defineProps<{ label: string, placeholder: string }>()
const emit = defineEmits<{ submit: [] }>()
function submit(event: KeyboardEvent) {
  if (event.isComposing) return
  event.preventDefault()
  emit('submit')
}
</script>

<template>
  <label class="search-box">
    <Search :size="17"/>
    <input v-model="query" type="search" maxlength="128" :aria-label="label" :placeholder="placeholder"
      @keydown.enter="submit">
  </label>
</template>

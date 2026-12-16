<script setup lang="ts">
import { computed } from 'vue'
import { sessionTime, type Session } from './model'

const props = defineProps<{ session: Session, byCreation?: boolean }>()
const date = computed(() => sessionTime(props.session, props.byCreation))
</script>

<template>
  <time :datetime="date.iso" :title="date.label + ' ' + date.full">{{ date.label }} {{ date.compact }}</time>
</template>

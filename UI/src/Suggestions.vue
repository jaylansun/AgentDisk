<script setup lang="ts">
import { computed, ref } from 'vue'
import { GlassButton } from '@thegw/liquidglass-vue'
import {
  ChevronDown, ChevronRight, CircleCheck, Files, Film, FolderClock, FolderLock, Image, Images, MessagesSquare, ScrollText,
} from '@lucide/vue'
import { size, sources, type Amount, type CleanupSource, type Insights } from './model'
import { suggestions, type Suggestion } from './insights'
import { analysis } from './library'

const props = defineProps<{ data: Insights, source: CleanupSource, logs: Amount, disabled: boolean, glass: boolean }>()
const emit = defineEmits<{ open: [item: Suggestion] }>()
const icons = { tasks: FolderClock, media: Images, sessions: MessagesSquare, logs: ScrollText,
  timeline: FolderLock, category: Files, safe: CircleCheck, frames: Film, generated: Image }
const expanded = ref(false)
const list = computed(() => suggestions(props.data, props.source, props.logs))
const focus = computed(() => props.source === 'all' && analysis.value.status === 'done'
  ? analysis.value.focus : undefined)
const visible = 4
const shown = computed(() => expanded.value ? list.value : list.value.slice(0, visible))
</script>

<template>
  <section class="suggestions" aria-label="清理建议">
    <p v-if="list.length" class="suggestion-note">以下为待核对的占用，部分项目重叠，均不参与一键清理。</p>
    <div v-else class="empty">
      <CircleCheck :size="24"/>没有需要额外核对的项目
    </div>
    <article v-for="(item, i) in shown" :key="item.action + i" class="suggestion" :data-action="item.action">
      <span class="insight-icon"><component :is="icons[item.action]" :size="21"/></span>
      <div class="insight-copy">
        <div class="insight-title">
          <h3>{{ item.title }}</h3>
          <small v-if="source === 'all' && item.source && !item.title.startsWith(sources[item.source].label)"
            class="source-caption">{{ sources[item.source].label }}</small>
          <small v-if="focus === item.action && shown.findIndex(s => s.action === focus) === i" class="agent-pick">建议先看</small>
        </div>
        <p>{{ item.detail }}</p>
      </div>
      <div class="insight-value">
        <strong>{{ size(item.amount) }}</strong>
        <small v-if="item.status" class="needs-review">{{ item.status }}</small>
        <small v-else-if="item.level" :class="'risk-' + item.level">{{ item.level === 'danger' ? '高风险' : '谨慎' }}</small>
        <small v-else>已保护</small>
      </div>
      <GlassButton v-if="glass && i < visible" size="sm" class="inspect-button" :pull="false" :live="false" :swell="false"
        :disabled="disabled" @click="emit('open', item)">
        {{ item.label }}<template #icon><ChevronRight :size="13"/></template>
      </GlassButton>
      <button v-else class="inspect-button" :disabled="disabled" @click="emit('open', item)">
        {{ item.label }}<ChevronRight :size="13"/>
      </button>
    </article>
    <button v-if="list.length > visible" class="link-button more-insights" :aria-expanded="expanded" @click="expanded = !expanded">
      {{ expanded ? '收起' : '再看 ' + (list.length - visible) + ' 条建议' }}<ChevronDown :size="14"/>
    </button>
  </section>
</template>

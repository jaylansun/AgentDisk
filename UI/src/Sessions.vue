<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ArrowLeft, Bookmark, BookmarkCheck, ChevronRight, Inbox, ShieldCheck } from '@lucide/vue'
import { parts, sessions, size, sources, total, type Scope, type Session } from './model'
import Mark from './Mark.vue'

const scope = defineModel<Scope>('scope', { required: true })
const selected = defineModel<string>('selected', { required: true })
const props = defineProps<{ saved: string[] }>()
const emit = defineEmits<{ keep: [id: string], review: [] }>()
const order = ref('recent')
const detailsOpen = ref(false)
const scrollList = ref<HTMLElement>()
let lastScroll = 0
const list = computed(() => {
  const rows = sessions.filter(s => scope.value === 'saved' ? props.saved.includes(s.id)
    : scope.value === 'all' ? s.source !== 'shared' : scope.value === s.source)
  return order.value === 'recent' ? rows : rows.sort((a, b) => total(b) - total(a))
})
const active = computed(() => list.value.find(s => s.id === selected.value) ?? list.value[0])
const isSaved = computed(() => !!active.value && props.saved.includes(active.value.id))
const reviewSize = computed(() => isSaved.value ? 0 : active.value?.sizes[3] ?? 0)

watch(scope, () => {
  selected.value = ''
  detailsOpen.value = false
})
function pick(s: Session) {
  lastScroll = scrollList.value?.scrollTop ?? 0
  selected.value = s.id
  detailsOpen.value = true
}
function shift(offset: number) {
  const index = list.value.indexOf(active.value) + offset
  if (!list.value[index]) return
  selected.value = list.value[index].id
  scrollList.value?.querySelectorAll('button')[index]?.focus()
}
function back() {
  detailsOpen.value = false
  nextTick(() => {
    if (scrollList.value) scrollList.value.scrollTop = lastScroll
    scrollList.value?.querySelector<HTMLButtonElement>('[aria-pressed=true]')?.focus({ preventScroll: true })
  })
}
function fromSearch() { detailsOpen.value = true }
defineExpose({ fromSearch })
</script>

<template>
  <section class="session-view" :class="{ 'detail-active': detailsOpen && active }">
    <div class="session-controls">
      <select v-model="scope" aria-label="会话来源">
        <option value="all">全部会话</option>
        <option value="codex">Codex</option>
        <option value="claude">Claude Code</option>
        <option value="shared">共享与未归属</option>
        <option value="saved">已保留</option>
      </select>
      <select v-model="order" aria-label="会话排序">
        <option value="recent">最近写入</option>
        <option value="size">占用最大</option>
      </select>
    </div>
    <div v-if="active" class="session-panes">
      <div ref="scrollList" class="session-list" aria-label="会话列表"
        @keydown.up.prevent="shift(-1)" @keydown.down.prevent="shift(1)">
        <button v-for="s in list" :key="s.id" class="pick" :aria-pressed="s.id === active.id" @click="pick(s)">
          <span><b>{{ s.name }}</b><BookmarkCheck v-if="saved.includes(s.id)" :size="14" aria-label="已保留"/></span>
          <small><Mark :kind="s.source"/>{{ s.when }}<span>{{ size(total(s)) }}</span></small>
        </button>
      </div>
      <section class="inspector" aria-label="会话详情" aria-live="polite" @keydown.esc="back">
        <button class="mobile-back link-button" @click="back"><ArrowLeft :size="16"/>返回列表</button>
        <div class="section-heading">
          <h2>{{ active.name }}</h2>
          <button v-if="active.source !== 'shared'" class="pill neutral" :aria-pressed="isSaved" @click="emit('keep', active.id)">
            <component :is="isSaved ? BookmarkCheck : Bookmark" :size="15"/>{{ isSaved ? '已保留' : '保留' }}
          </button>
        </div>
        <p class="secondary">{{ sources[active.source].label }} · {{ active.when }} 写入</p>
        <div class="measure">{{ size(total(active)) }}<small>{{ active.files }} 个文件</small></div>
        <div class="stack" aria-hidden="true">
          <template v-for="(mb, index) in active.sizes" :key="index">
            <span v-if="mb" :style="{ flex: mb, background: 'var(--'+parts[index].color+')' }"/>
          </template>
        </div>
        <template v-for="(mb, index) in active.sizes" :key="index">
          <div v-if="mb" class="part-row">
            <i class="dot" :style="{ background: 'var(--'+parts[index].color+')' }"></i>
            <span>{{ active.source === 'shared' ? '共享文件' : index === 3 ? active.candidate?.name : parts[index].name }}
              <small>{{ index === 3 && isSaved ? '已排除' : parts[index].note }}</small>
            </span>
            <b>{{ size(mb) }}</b>
          </div>
        </template>
        <details :key="active.id"><summary>关联依据</summary><p class="secondary">{{ active.reason }}</p></details>
        <button v-if="reviewSize" class="link-button" @click="emit('review')">查看清理计划<ChevronRight :size="14"/></button>
        <div v-else class="quiet-note"><ShieldCheck :size="16"/>{{ isSaved ? '已保留，不会进入清理计划' : '无可审查项' }}</div>
      </section>
    </div>
    <div v-else class="empty"><Inbox/>暂无已保留会话
      <button class="link-button" @click="scope = 'all'">查看全部会话</button>
    </div>
  </section>
</template>

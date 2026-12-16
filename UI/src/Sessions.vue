<script setup lang="ts">
import { risk } from './risk'
import { purposes } from './insights'
import { computed, nextTick, ref, watch } from 'vue'
import { ArrowLeft, Bookmark, BookmarkCheck, FolderSearch, Inbox, Pencil, ShieldCheck } from '@lucide/vue'
import { size, sources, when, type Eligible, type Entry, type Scope, type Session, type Subset } from './model'
import { call, updateEligible, report, reveal, scanning, snapshot, usePage } from './library'
import Mark from './Mark.vue'
import Pager from './Pager.vue'

const scope = defineModel<Scope>('scope', { required: true })
const props = defineProps<{ focus?: Session, subset?: Subset }>()
defineEmits<{ disk: [scope: Scope], cleanup: [scope: Scope] }>()
const origin = computed(() => scope.value === 'codex' || scope.value === 'claude' ? scope.value : undefined)
const order = ref(props.subset === undefined ? 'recent' : 'size')
const subset = ref<Subset>(props.subset ?? '')
watch(scope, () => { subset.value = '' })
const minimum = ref(0)
const selected = ref(props.focus?.id)
const detailsOpen = ref(!!props.focus)
const scrollList = ref<HTMLElement>()
const editing = ref(false)
const alias = ref('')
const saving = ref(false)
let lastScroll = 0
const { data, offset, busy, load } = usePage<Session>('sessions', () => ({
  scope: scope.value, order: order.value, query: '', minimum: minimum.value, subset: subset.value,
  anchor: props.focus?.source === scope.value && order.value === 'recent' && !minimum.value ? props.focus.id : '',
}))
const active = computed(() => data.value.rows.find(s => s.id === selected.value) ?? data.value.rows[0])
const members = usePage<Entry>('items', () => active.value
  ? { group: active.value.id, parent: '', largest: false, descending: true } : undefined)
const files = members.data

watch([scope, order, minimum, subset], () => {
  selected.value = undefined
  detailsOpen.value = false
})
watch(active, () => { editing.value = false })
watch(data, () => nextTick(() => {
  scrollList.value?.querySelector('[aria-pressed=true]')?.scrollIntoView({ block: 'nearest' })
}))
function pick(s: Session) {
  lastScroll = scrollList.value?.scrollTop ?? 0
  selected.value = s.id
  detailsOpen.value = true
}
function shift(direction: number) {
  const i = data.value.rows.indexOf(active.value) + direction
  if (!data.value.rows[i]) return
  selected.value = data.value.rows[i].id
  scrollList.value?.querySelectorAll('button')[i]?.focus()
}
function back() {
  if (editing.value) { editing.value = false; return }
  detailsOpen.value = false
  nextTick(() => {
    if (scrollList.value) scrollList.value.scrollTop = lastScroll
    scrollList.value?.querySelector<HTMLButtonElement>('[aria-pressed=true]')?.focus({ preventScroll: true })
  })
}
async function edit(saved: boolean, name: string) {
  if (saving.value || scanning.value) return
  saving.value = true
  const value = await call<Eligible>('edit', { snapshot: snapshot.value, id: active.value.id, saved, alias: name })
  if (value) {
    updateEligible(value)
    const last = !saved && scope.value === 'saved' && data.value.rows.length === 1
    await load(last ? Math.max(0, offset.value - 50) : offset.value)
    editing.value = false
  }
  saving.value = false
}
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
      <select v-model.number="minimum" aria-label="最小占用">
        <option :value="0">全部大小</option>
        <option v-for="n in [1,10,100,1024]" :key="n" :value="n">≥ {{ n }} MiB</option>
      </select>
      <span class="secondary">{{ data.count ?? 0 }} 项</span>
      <button class="link-button" @click="$emit('cleanup', origin ?? 'all')">清理空间</button>
    </div>
    <div v-if="subset" class="session-filter">
      <span>{{ subset === 'archived' ? '含归档文件的会话' : '30 天未写入的会话' }} · 已排除保留项</span>
      <button class="link-button" @click="subset = ''">显示全部会话</button>
    </div>
    <div v-if="origin && report" class="session-allocation">
      <span>{{ sources[origin].label }} 会话记录 {{ size(report.attributed[origin]) }}</span>
      <button class="link-button" @click="$emit('disk', origin)">
        其他文件 {{ size(report.sizes[origin] - report.attributed[origin]) }} · 查看目录
      </button>
    </div>
    <div v-if="active" class="session-panes" :aria-busy="busy">
      <div class="session-browser">
        <div ref="scrollList" class="session-list" aria-label="会话列表"
          @keydown.up.prevent="shift(-1)" @keydown.down.prevent="shift(1)">
          <button v-for="s in data.rows" :key="s.id" class="pick" :aria-pressed="s.id === active.id"
            :title="s.name" @click="pick(s)">
            <span><b class="truncate">{{ s.name }}</b><BookmarkCheck v-if="s.saved" :size="14" aria-label="已保留"/></span>
            <small><Mark :kind="s.source"/>{{ when(s.modified) }}<span>{{ size(s.amount) }}</span></small>
          </button>
        </div>
        <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="load"/>
      </div>
      <section class="inspector" aria-label="会话详情" @keydown.esc="back">
        <button class="mobile-back link-button" @click="back"><ArrowLeft :size="16"/>返回列表</button>
        <div class="section-heading">
          <h2>{{ active.name }}</h2>
          <button v-if="active.uuid" class="pill neutral" :aria-pressed="active.saved" :disabled="saving || scanning"
            @click="edit(!active.saved, active.alias)">
            <component :is="active.saved ? BookmarkCheck : Bookmark" :size="15"/>
            {{ active.saved ? '已保留' : '保留' }}
          </button>
        </div>
        <p class="secondary">{{ sources[active.source].label }} · {{ when(active.modified, true) }} 写入</p>
        <p v-if="active.archived" class="secondary">含归档记录 {{ size(active.archived) }}，会话与索引请在原应用管理。</p>
        <div v-if="active.uuid">
          <form v-if="editing" class="alias" @submit.prevent="edit(active.saved, alias)">
            <input v-model="alias" aria-label="本地别名" maxlength="64" placeholder="留空恢复默认名称">
            <button type="submit" class="link-button" :disabled="saving || scanning">保存</button>
            <button type="button" class="link-button" @click="editing = false">取消</button>
          </form>
          <button v-else class="link-button" @click="alias = active.alias; editing = true">
            <Pencil :size="13"/>编辑本地别名
          </button>
        </div>
        <div class="measure">{{ size(active.amount) }}<small>{{ active.files.toLocaleString() }} 个文件</small></div>
        <p class="secondary">逻辑大小 {{ size(active.logical) }}</p>
        <div class="quiet-note"><ShieldCheck :size="16"/>{{
          !active.uuid ? '未分配给具体会话，保留在原位置' :
          active.saved ? '已保留此会话及可关联的日志' : '会话记录始终受保护' }}</div>
        <details :key="active.id">
          <summary>关联依据</summary>
          <template v-if="active.uuid">
            <p class="secondary selectable">记录 ID {{ active.uuid }}</p>
            <p v-if="active.project" class="secondary selectable">项目目录 {{ active.project }}</p>
            <p class="secondary">{{ active.source === 'codex' ? '按记录和归档文件名中的同一 ID 归组。' :
              '按项目目录及记录 ID 归组，包含明确归属的子会话记录。' }}未读取聊天正文。</p>
          </template>
          <p v-else class="secondary">这里汇总缺少明确会话标识的文件和共享文件，已计入扫描总量，不重复分配。</p>
        </details>
        <div v-if="active.related?.length" class="related-files">
          <h3>同一 ID 的其他文件</h3>
          <p class="secondary">按目录标识关联，未重复计入会话记录。</p>
          <button v-for="entry in active.related" :key="entry.id" class="file-row"
            :aria-label="'在 Finder 中显示' + purposes[entry.family][0]" @click="reveal(entry.id)">
            <span>{{ purposes[entry.family][0] }}<small>{{ entry.count.toLocaleString() }} 个文件</small></span>
            <b>{{ size(entry.amount) }}</b><FolderSearch :size="15"/>
          </button>
        </div>
        <h3>{{ active.uuid ? '会话文件' : '相关文件' }}</h3>
        <div v-if="!members.busy.value" class="member-list">
          <button v-for="file in files.rows" :key="file.id" class="file-row" :title="file.path"
            :aria-label="'在 Finder 中显示 ' + file.name" @click="reveal(file.id)">
            <span class="truncate">{{ file.name }}<small class="truncate">{{ file.kind }} · {{ file.path }}</small></span>
            <span v-if="file.risk" class="risk-label" :class="'risk-' + file.risk"
              :title="risk[file.risk].note">{{ risk[file.risk].title }}</span>
            <b>{{ size(file.amount) }}</b><FolderSearch :size="15"/>
          </button>
        </div>
        <Pager :offset="members.offset.value" :more="files.more" :length="files.rows.length" @load="members.load"/>
      </section>
    </div>
    <div v-else class="empty"><Inbox/>{{ busy ? '正在读取索引' : scope === 'saved' ? '暂无已保留会话' : '没有符合筛选条件的记录' }}
      <button class="link-button" @click="scope = 'all'; minimum = 0; subset = ''">查看全部会话</button>
      <button v-if="scope !== 'shared'" class="link-button" @click="scope = 'shared'; minimum = 0">查看共享与未归属</button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { risk } from './risk'
import { purposes } from './insights'
import { computed, nextTick, onScopeDispose, ref, watch } from 'vue'
import { ArrowLeft, Bookmark, BookmarkCheck, ChevronDown, FolderSearch, Inbox, Pencil, ShieldCheck, Trash2 } from '@lucide/vue'
import { defaultSessionOrder, size, sources, when, type Eligible, type Entry, type MoveOutcome, type Scope, type Session, type Subset } from './model'
import { call, finishMove, moving, notice, readSessions, report, reveal, scanning, snapshot, stopSessionRead,
         summarizing, updateEligible, usePage } from './library'
import Mark from './Mark.vue'
import SessionTime from './SessionTime.vue'
import Pager from './Pager.vue'
import './sessions.css'

const scope = defineModel<Scope>('scope', { required: true })
const props = defineProps<{ focus?: Pick<Session, 'source' | 'id'>, subset?: Subset, obscured?: boolean }>()
const emit = defineEmits<{ disk: [scope: Scope], cleanup: [scope: Scope], reviewed: [result: MoveOutcome] }>()
const origin = computed(() => scope.value === 'codex' || scope.value === 'claude' ? scope.value : undefined)
const order = ref(defaultSessionOrder)
const subset = ref<Subset>(props.subset ?? '')
watch(scope, () => { subset.value = '' })
const minimum = ref(0)
const selected = ref(props.focus?.id)
const detailsOpen = ref(!!props.focus)
// Jump to the search hit once. Changing filters or sort should start on page one.
const anchor = ref(props.focus?.source === scope.value ? props.focus.id : '')
watch([scope, order, minimum, subset], () => {
  anchor.value = ''
  selected.value = undefined
  detailsOpen.value = false
}, { flush: 'sync' })
const scrollList = ref<HTMLElement>()
const editing = ref(false)
const alias = ref('')
const saving = ref(false)
let lastScroll = 0
const { data, offset, busy, load } = usePage<Session>('sessions', () => ({
  scope: scope.value, order: order.value, query: '', minimum: minimum.value, subset: subset.value,
  anchor: anchor.value,
}))
const active = computed(() => data.value.rows.find(s => s.id === selected.value) ?? data.value.rows[0])
const began = computed(() => active.value?.created || active.value?.brief?.created || active.value?.brief?.firstAt)
const recent = computed(() => active.value?.activity || active.value?.brief?.lastAt || active.value?.modified)
const recentISO = computed(() => recent.value > 0 && when(recent.value) !== '—'
  ? new Date(recent.value * 1000).toISOString() : undefined)
const members = usePage<Entry>('items', () => active.value
  ? { group: active.value.id, parent: '', largest: false, descending: true } : undefined)
const files = members.data
const pending = ref(false)
const locked = computed(() => !!summarizing.value || pending.value || saving.value || scanning.value || moving.value || busy.value)
const remaining = computed(() => data.value.rows.filter(s => s.readable && !s.brief).map(s => s.id))
const inspector = ref<HTMLElement>()
const visible = ref(false)
const foreground = ref(!document.hidden)
function visibility() { foreground.value = !document.hidden }
document.addEventListener('visibilitychange', visibility)
let alive = true
onScopeDispose(() => {
  alive = false
  document.removeEventListener('visibilitychange', visibility)
})
watch(inspector, (el, _, onCleanup) => {
  visible.value = !!el && el.getClientRects().length > 0
  if (!el) return
  const observer = new ResizeObserver(() => { visible.value = el.getClientRects().length > 0 })
  observer.observe(el)
  onCleanup(() => observer.disconnect())
}, { flush: 'post' })

function titleLabel(s: Session) {
  if (s.alias) return '本地别名'
  if (s.indexedTitle) {
    if (s.titleKind === 'title') return '记录标题'
    if (s.titleKind === 'summary') return '索引摘要'
    return '原会话标题'
  }
  if (s.nickname) return '子智能体'
  if (s.brief?.title) return '需求摘录'
  return '未找到原会话标题'
}

// Only the currently visible detail can request one bounded local excerpt.
// Ignore late results after navigation, a switch change, or a rescan.
const previewId = computed(() => {
  const item = active.value
  if (!data.value.autoPreview || !item?.readable || item.brief || locked.value || editing.value ||
      props.obscured || !foreground.value || !visible.value) return
  return item.id
})
watch(previewId, (id, _, onCleanup) => {
  if (!id) return
  const before = snapshot.value
  let valid = true
  const timer = window.setTimeout(async () => {
    if (id !== previewId.value || !inspector.value?.getClientRects().length) return
    const part = await call<Pick<Session, 'name' | 'indexedTitle' | 'titleKind' | 'brief'>>(
      'sessionExcerpt', { snapshot: before, id })
    if (!valid || before !== snapshot.value || id !== previewId.value) return
    const change = part ?? { brief: { reason: '本次预览不可用' } }
    data.value = { ...data.value,
      rows: data.value.rows.map(item => item.id === id ? { ...item, ...change } : item) }
  }, 120)
  onCleanup(() => {
    valid = false
    window.clearTimeout(timer)
  })
})

async function recognize(ids: string[]) {
  if (locked.value || !ids.length) return
  const before = snapshot.value
  const response = await readSessions(ids)
  if (!alive || !response || before !== snapshot.value) return
  if (response.skipped) notice.value = '已摘录 ' + response.ready + ' 条，另有 ' + response.skipped + ' 条未能提取'
  await load(offset.value)
}

async function changePreview(event: Event) {
  const input = event.target as HTMLInputElement
  const enabled = input.checked
  if (locked.value) return
  pending.value = true
  const changed = await call<boolean>('setSessionPreviews', { snapshot: snapshot.value, enabled })
  if (alive && changed) {
    notice.value = ''
    await load(offset.value)
  } else input.checked = !enabled
  pending.value = false
}

async function removeRecord() {
  const item = active.value
  if (locked.value || !item?.uuid || item.protection) return
  const before = snapshot.value
  pending.value = true
  notice.value = ''
  const plan = await call<{ token: string }>('previewSession', { snapshot: before, id: item.id })
  if (plan) {
    if (alive && before === snapshot.value && !scanning.value && item.id === active.value?.id) {
      await finishMove(plan.token, result => emit('reviewed', result))
    } else {
      void call('decline', { snapshot: before, token: plan.token })
    }
  }
  pending.value = false
}


watch(() => active.value?.id, () => { editing.value = false })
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
  if (locked.value) return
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
    <slot/>
    <div class="session-controls" :inert="!!summarizing || pending || moving">
      <label class="select-glass">
        <select v-model="scope" aria-label="会话来源">
          <option value="all">全部会话</option>
          <option value="codex">Codex</option>
          <option value="claude">Claude Code</option>
          <option value="shared">共享与未归属</option>
          <option value="saved">已保留</option>
        </select>
        <ChevronDown :size="13"/>
      </label>
      <label class="select-glass">
        <select v-model="order" aria-label="会话排序">
          <option value="size">占用最大</option>
          <option value="recent">最近活动</option>
          <option value="created">创建时间</option>
        </select>
        <ChevronDown :size="13"/>
      </label>
      <label class="select-glass">
        <select v-model.number="minimum" aria-label="最小占用">
          <option :value="0">全部大小</option>
          <option v-for="n in [1,10,100,1024]" :key="n" :value="n">≥ {{ n }} MiB</option>
        </select>
        <ChevronDown :size="13"/>
      </label>
      <span class="secondary">{{ data.count ?? 0 }} 项</span>
      <label v-if="scope !== 'shared' && data.autoPreview != null" class="toggle-row excerpt-toggle"
        title="仅在本机预览当前会话的对话片段，关闭后清除本次摘录">
        自动摘录
        <input type="checkbox" role="switch" :disabled="locked" :checked="data.autoPreview" @change="changePreview">
      </label>
      <button class="link-button" @click="$emit('cleanup', origin ?? 'all')">清理空间</button>
    </div>
    <div v-if="summarizing" class="brief-progress" role="status">
      <progress v-if="summarizing.count" :max="summarizing.count" :value="summarizing.done"/>
      正在本机提取 {{ summarizing.done }} / {{ summarizing.count }}
      <button class="link-button" @click="stopSessionRead()">停止读取</button>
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
      <div class="session-browser" :inert="!!summarizing || pending || moving">
        <div ref="scrollList" class="session-list" aria-label="会话列表"
          @keydown.up.prevent="shift(-1)" @keydown.down.prevent="shift(1)">
          <button v-for="s in data.rows" :key="s.id" class="pick" :aria-pressed="s.id === active.id"
            :title="s.name" @click="pick(s)">
            <span><b class="truncate">{{ s.name }}</b><BookmarkCheck v-if="s.saved" :size="14" aria-label="已保留"/></span>
            <span class="session-snippet" v-if="s.parentTitle || (s.alias && s.indexedTitle)">
              <span class="truncate">{{ s.parentTitle ? '所属会话 · ' + s.parentTitle : s.indexedTitle }}</span>
            </span>
            <small><Mark :kind="s.source"/>
              <SessionTime :session="s" :by-creation="order === 'created'"/>
              <span>{{ size(s.amount) }}</span>
            </small>
          </button>
        </div>
        <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="load"/>
        <div class="brief-batch" v-if="data.autoPreview && remaining.length > 1">
          <button class="link-button" :disabled="locked" @click="recognize(remaining)">批量摘录本页…</button>
        </div>
      </div>
      <section ref="inspector" class="inspector" aria-label="会话详情" @keydown.esc="back">
        <button class="mobile-back link-button" @click="back"><ArrowLeft :size="16"/>返回列表</button>
        <div class="section-heading">
          <h2 class="selectable">{{ active.name }}</h2>
          <button v-if="active.uuid" class="pill neutral" :aria-pressed="active.saved" :disabled="locked"
            @click="edit(!active.saved, active.alias)">
            <component :is="active.saved ? BookmarkCheck : Bookmark" :size="15"/>
            {{ active.saved ? '已保留' : '保留' }}
          </button>
        </div>
        <div class="session-meta">
          <span>{{ sources[active.source].label }}<template v-if="active.uuid"> · {{ titleLabel(active) }}</template></span>
          <button v-if="active.uuid && !editing" class="link-button" :disabled="locked"
            @click="alias = active.alias; editing = true"><Pencil :size="12"/>编辑本地别名</button>
        </div>
        <form v-if="editing" class="alias" @submit.prevent="edit(active.saved, alias)">
          <input v-model="alias" aria-label="本地别名" maxlength="64" placeholder="留空恢复默认名称">
          <button type="submit" class="link-button" :disabled="locked">保存</button>
          <button type="button" class="link-button" @click="editing = false">取消</button>
        </form>
        <div v-if="active.alias && active.indexedTitle" class="name-reference selectable">
          原会话标题 · {{ active.indexedTitle }}
        </div>
        <div v-if="active.parentTitle" class="name-reference selectable">所属会话 · {{ active.parentTitle }}</div>
        <dl class="session-dates">
          <div v-if="active.uuid">
            <dt>{{ !active.created && !active.brief?.created && active.brief?.firstAt ? '首条消息' : '创建时间' }}</dt>
            <dd><time v-if="began" :datetime="new Date(began * 1000).toISOString()">{{ when(began, true) }}</time>
              <span v-else>暂无记录</span></dd>
          </div>
          <div>
            <dt>{{ active.activity ? '最近活动' : active.brief?.lastAt ? '末条消息' : '文件修改时间' }}</dt>
            <dd><time :datetime="recentISO">{{ when(recent, true) }}</time></dd>
          </div>
        </dl>
        <div v-if="active.readable && data.autoPreview" class="session-brief" aria-label="会话概述">
          <div class="brief-heading">
            <h3>会话概述</h3>
            <small>{{ active.brief?.partial ? '部分片段' : '本机摘录' }}</small>
          </div>
          <dl v-if="active.brief?.start" class="selectable">
            <dt>{{ active.brief.partial ? '需求摘录' : '最初需求' }}</dt><dd>{{ active.brief.start }}</dd>
            <template v-if="active.brief.latest"><dt>后续要求</dt><dd>{{ active.brief.latest }}</dd></template>
            <dt>回复摘录</dt><dd>{{ active.brief.reply || '未找到对应回复，进度未知' }}</dd>
          </dl>
          <p v-else class="secondary">{{ active.brief?.reason || '正在本机提取…' }}</p>
        </div>
        <div class="record-summary">
          <div class="measure">{{ size(active.amount) }}<small>{{ active.files.toLocaleString() }} 个文件</small></div>
          <button v-if="active.uuid && !active.protection" class="pill record-remove" :disabled="locked"
            @click="removeRecord"><Trash2 :size="14"/>删除本地记录…</button>
        </div>
        <p v-if="active.archived || active.subrecords" class="secondary">
          <span v-if="active.archived">含归档记录 {{ size(active.archived) }}</span>
          <span v-if="active.subrecords">含 {{ active.subrecords }} 份子会话记录</span>
        </p>
        <div class="quiet-note record-note"><ShieldCheck :size="15"/>{{
          !active.uuid ? '未分配给具体会话，保留在原位置' : active.protection ||
          '仅移入废纸篓。可能无法继续对话，原应用仍可能显示标题。保留项目和附件。' }}</div>
        <details :key="active.id">
          <summary>关联依据</summary>
          <template v-if="active.uuid">
            <p v-if="active.updated && active.updated !== active.activity" class="secondary">会话更新时间 {{ when(active.updated, true) }}</p>
            <p v-if="active.activity || active.brief?.lastAt" class="secondary">文件修改时间 {{ when(active.modified, true) }}</p>
            <p class="secondary">逻辑大小 {{ size(active.logical) }}</p>
            <p class="secondary selectable">记录 ID {{ active.uuid }}</p>
            <p v-if="active.project" class="secondary selectable">项目目录 {{ active.project }}</p>
            <p class="secondary">{{ active.source === 'codex' ? '按记录和归档文件名中的同一 ID 归组。' :
              '按项目目录及记录 ID 归组，包含明确归属的子会话记录。' }}扫描时仅读取文件元数据。</p>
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
          <button v-for="file in files.rows" :key="file.id" class="file-row file-columns" :title="file.path"
            :aria-label="'在 Finder 中显示 ' + file.name" @click="reveal(file.id)">
            <span class="truncate">{{ file.name }}<small class="truncate">{{ file.kind }} · {{ file.path }}</small></span>
            <span v-if="active.uuid && !active.protection" class="risk-label risk-protected">不参与一键清理</span>
            <span v-else-if="file.risk" class="risk-label" :class="'risk-' + file.risk"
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

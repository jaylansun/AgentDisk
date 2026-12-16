<script setup lang="ts">
import { risk } from './risk'
import { purposes } from './insights'
import { computed, nextTick, onScopeDispose, ref, watch } from 'vue'
import { ArrowLeft, Bookmark, BookmarkCheck, FolderSearch, Inbox, Pencil, ShieldCheck, TextSearch, Trash2 } from '@lucide/vue'
import { size, sources, when, type Eligible, type Entry, type MoveOutcome, type Scope, type Session, type Subset } from './model'
import { call, finishMove, moving, notice, readSessions, report, reveal, scanning, snapshot, stopSessionRead,
         summarizing, updateEligible, usePage } from './library'
import Mark from './Mark.vue'
import Pager from './Pager.vue'
import './sessions.css'

const scope = defineModel<Scope>('scope', { required: true })
const props = defineProps<{ focus?: Pick<Session, 'source' | 'id'>, subset?: Subset }>()
const emit = defineEmits<{ disk: [scope: Scope], cleanup: [scope: Scope], reviewed: [result: MoveOutcome] }>()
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
const pending = ref(false)
const locked = computed(() => !!summarizing.value || pending.value || saving.value || scanning.value || moving.value || busy.value)
const titleAvailable = computed(() => data.value.indexAvailable && !data.value.titlesLoaded &&
  data.value.rows.some(s => s.readable && s.source === 'codex'))
const remaining = computed(() => data.value.rows.filter(s => s.readable && !s.brief).map(s => s.id))
const identified = computed(() => data.value.titlesLoaded || data.value.hasBriefs)
let alive = true
onScopeDispose(() => { alive = false })

async function recognize(ids?: string[]) {
  if (locked.value || (ids && !ids.length)) return
  const before = snapshot.value
  const response = await readSessions(ids)
  if (!alive || !response || before !== snapshot.value) return
  if ('count' in response && !response.count) notice.value = '没有匹配的标题，可单独查看概述'
  if ('skipped' in response && ids && ids.length > 1 && response.skipped) {
    notice.value = '已生成 ' + response.ready + ' 条概述，另有 ' + response.skipped + ' 条未能提取'
  }
  await load(offset.value)
}

async function clearBriefs() {
  if (locked.value) return
  pending.value = true
  const cleared = await call<boolean>('clearSessionBriefs', { snapshot: snapshot.value })
  if (alive && cleared) {
    notice.value = ''
    await load(offset.value)
  }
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
      <button v-if="titleAvailable" class="link-button session-title-action" :disabled="locked" @click="recognize()">
        <TextSearch :size="15"/>载入 Codex 标题…
      </button>
      <button v-if="identified" class="link-button" :disabled="locked" @click="clearBriefs">清除本次预览</button>
      <button v-else-if="!titleAvailable" class="link-button" @click="$emit('cleanup', origin ?? 'all')">清理空间</button>
    </div>
    <div v-if="summarizing" class="brief-progress" role="status">
      <progress v-if="summarizing.count" :max="summarizing.count" :value="summarizing.done"/>
      {{ summarizing.count ? '正在本机提取 ' + summarizing.done + ' / ' + summarizing.count : '正在载入标题' }}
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
        <div class="brief-batch" v-if="remaining.length > 1">
          <button class="link-button" :disabled="locked" @click="recognize(remaining)">概述本页 {{ remaining.length }} 条…</button>
        </div>
        <div ref="scrollList" class="session-list" aria-label="会话列表"
          @keydown.up.prevent="shift(-1)" @keydown.down.prevent="shift(1)">
          <button v-for="s in data.rows" :key="s.id" class="pick" :aria-pressed="s.id === active.id"
            :title="s.name" @click="pick(s)">
            <span><b class="truncate">{{ s.name }}</b><BookmarkCheck v-if="s.saved" :size="14" aria-label="已保留"/></span>
            <span class="session-snippet" v-if="s.brief?.latest || s.brief?.reply">
              <span class="truncate">{{ s.brief.latest || s.brief.reply }}</span>
            </span>
            <small><Mark :kind="s.source"/>{{ when(s.modified) }}<span>{{ size(s.amount) }}</span></small>
          </button>
        </div>
        <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="load"/>
      </div>
      <section class="inspector" aria-label="会话详情" @keydown.esc="back">
        <button class="mobile-back link-button" @click="back"><ArrowLeft :size="16"/>返回列表</button>
        <div class="section-heading">
          <h2>{{ active.name }}</h2>
          <button v-if="active.uuid" class="pill neutral" :aria-pressed="active.saved" :disabled="locked"
            @click="edit(!active.saved, active.alias)">
            <component :is="active.saved ? BookmarkCheck : Bookmark" :size="15"/>
            {{ active.saved ? '已保留' : '保留' }}
          </button>
        </div>
        <div class="session-meta">
          <span>{{ sources[active.source].label }} · {{ when(active.modified, true) }}</span>
          <button v-if="active.uuid && !editing" class="link-button" :disabled="locked"
            @click="alias = active.alias; editing = true"><Pencil :size="12"/>编辑本地别名</button>
        </div>
        <form v-if="editing" class="alias" @submit.prevent="edit(active.saved, alias)">
          <input v-model="alias" aria-label="本地别名" maxlength="64" placeholder="留空恢复默认名称">
          <button type="submit" class="link-button" :disabled="locked">保存</button>
          <button type="button" class="link-button" @click="editing = false">取消</button>
        </form>
        <div v-if="active.readable" class="session-brief" aria-label="会话概述">
          <div class="brief-heading">
            <h3>会话概述</h3>
            <small v-if="active.brief?.start">{{ active.brief.partial ? '部分片段' : '本机摘录' }}</small>
            <button v-else class="link-button brief-one" :disabled="locked" @click="recognize([active.id])">
              {{ active.brief?.reason ? '重新提取…' : '生成概述…' }}
            </button>
          </div>
          <dl v-if="active.brief?.start" class="selectable">
            <dt>{{ active.brief.partial ? '需求摘录' : '最初需求' }}</dt><dd>{{ active.brief.start }}</dd>
            <template v-if="active.brief.latest"><dt>后续要求</dt><dd>{{ active.brief.latest }}</dd></template>
            <dt>回复摘录</dt><dd>{{ active.brief.reply || '未找到对应回复，进度未知' }}</dd>
          </dl>
          <p v-else class="secondary">{{ active.brief?.reason || '授权后只在本机提取需求和回复，不联网，不调用模型。' }}</p>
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
            <p v-if="active.indexedTitle" class="secondary selectable">Codex 标题 {{ active.indexedTitle }}</p>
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
          <button v-for="file in files.rows" :key="file.id" class="file-row" :title="file.path"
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

<script setup lang="ts">
import { risk } from './risk'
import { computed, ref, watch } from 'vue'
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, File, Folder, FolderPlus, FolderSearch, ShieldCheck } from '@lucide/vue'
import { distribution, size, total, when, type DiskView, type Entry, type Scope } from './model'
import { diskProgress, diskReport, report, reveal, scan, scanDisk, scanning, usePage, volume } from './library'
import type { DiskLanding } from './volume'
import DiskShortcut from './DiskShortcut.vue'
import VolumeView from './VolumeView.vue'
import Mark from './Mark.vue'
import Pager from './Pager.vue'
import UsageTrends from './UsageTrends.vue'

const props = defineProps<{ source: string, view: DiskView, landing: DiskLanding }>()
defineEmits<{ cleanup: [source: Scope], sessions: [source: Scope], apps: [], history: [], safe: [] }>()
const filter = ref(props.source === 'shared' ? 'all' : props.source)
const parent = ref('')
const view = ref<DiskView>(props.view === 'volume' ? 'folders' : props.view)
const full = ref(props.view === 'volume' || !!diskProgress.value ||
  (!!diskReport.value && props.source === 'all' && props.view === 'folders'))
const whole = computed(() => full.value && (!!diskProgress.value || !!diskReport.value))
defineExpose({ whole })
watch(diskProgress, value => { if (value) full.value = true })
watch(() => props.source, value => {
  if (value === 'shared') { full.value = false; show() }
})
function openVolume() {
  full.value = true
  if (!diskReport.value) void scanDisk()
}
const largest = computed(() => view.value === 'largest')
const descending = ref(true)
const list = ref<HTMLElement>()
const parts = computed(() => distribution(volume.value, report.value))
const custom = computed(() => report.value?.roots.find(r => r.custom))
const { data, busy, offset, load } = usePage<Entry>('items', () => whole.value || view.value === 'trends' ? undefined : ({
  parent: parent.value, largest: largest.value, descending: descending.value, group: '',
}))
const rows = computed(() => data.value.rows.filter(row =>
  !row.key || filter.value === 'all' || filter.value === row.source))
const current = computed(() => data.value.crumbs?.at(-1))
watch(data, () => list.value?.scrollTo(0, 0))

function show(id = '', selected: DiskView = 'folders') {
  parent.value = id
  view.value = selected
  if (selected !== 'folders') filter.value = 'all'
}
function inspect(key: string) {
  if (key === 'other') return openVolume()
  show()
  filter.value = key === 'codex' || key === 'claude' ? key : 'all'
}
</script>

<template>
  <VolumeView v-if="whole" :landing="landing" @quick="full = false"
    @agent="$emit('cleanup', 'all')" @apps="$emit('apps')" @history="$emit('history')" @safe="$emit('safe')"/>
  <section v-else-if="report" class="disk-view">
    <div class="section-heading disk-head">
      <h2 class="with-mark"><Mark kind="drive"/>启动磁盘</h2>
      <div class="inline-actions">
        <button class="link-button" @click="$emit('cleanup', filter === 'codex' || filter === 'claude' ? filter : 'all')">
          返回空间清理
        </button>
        <button class="pill neutral" :disabled="scanning" @click="scan('choose')">
          <FolderPlus :size="16"/>{{ custom ? '更换目录' : '选择目录' }}
        </button>
      </div>
    </div>
    <div v-if="volume" class="stack" aria-hidden="true">
      <span v-for="part in parts.slice(0,-1)" :key="part.id"
        :style="{ width: part.amount / volume.total * 100 + '%', background: 'var(--'+part.color+')' }"/>
    </div>
    <div v-if="volume" class="legend">
      <button v-for="part in parts.slice(0, -1)" :key="part.id" @click="inspect(part.id)">
        <i class="dot" :style="{ background: 'var(--'+part.color+')' }"></i>
        <span>{{ part.label }}</span><strong>{{ size(part.amount) }}</strong>
      </button>
    </div>
    <DiskShortcut compact @open="openVolume"/>
    <h3 class="quick-scope">{{ custom ? '快速扫描与自选目录' : '快速扫描范围' }}</h3>
    <div v-if="custom" class="notice">
      <span>本次自选目录 {{ custom.path }}</span>
      <button class="link-button" :disabled="scanning" @click="scan('forget')">移出范围</button>
    </div>
    <details class="skip-list">
      <summary>{{ report.complete ? '已扫描' : '部分未读' }} {{ report.files.toLocaleString() }} 个文件
        <template v-if="total(report.skips)"> · 跳过 {{ total(report.skips) }} 项</template>
      </summary>
      <p class="secondary scan-tally">占用 {{ size(total(report.sizes)) }} · 逻辑大小 {{ size(report.logical) }}
        · 磁盘可用 {{ size(volume?.free) }}</p>
      <span v-for="(count, reason) in report.skips" :key="reason">{{ reason }} {{ count }}</span>
    </details>
    <div class="section-heading small-heading disk-tabs">
      <div class="tab-group">
        <button :aria-pressed="view === 'folders'" @click="show()">目录</button>
        <button :aria-pressed="largest" @click="show('', 'largest')">大文件</button>
        <button :aria-pressed="view === 'trends'" @click="show('', 'trends')">占用趋势</button>
      </div>
      <label v-if="view === 'folders' && !parent" class="select-glass">
        <select v-model="filter" aria-label="目录来源">
          <option value="all">全部来源</option><option value="codex">Codex</option>
          <option value="claude">Claude Code</option>
        </select>
        <ChevronDown :size="13"/>
      </label>
      <button v-if="view !== 'trends'" class="link-button" @click="descending = !descending">
        按大小<component :is="descending ? ArrowDown : ArrowUp" :size="14"/>
      </button>
    </div>
    <UsageTrends v-if="view === 'trends'" @folders="inspect('all')" @sessions="$emit('sessions', $event)"/>
    <template v-else>
      <div v-if="parent" class="crumbs">
        <button class="link-button" @click="show()">扫描范围</button>
        <template v-for="part in data.crumbs" :key="part.id">
          <ChevronRight :size="12"/><button class="link-button" @click="show(part.id)">{{ part.name }}</button>
        </template>
      </div>
      <p v-if="parent && current" class="secondary">
        此目录共 {{ current.files.toLocaleString() }} 个文件 · 占用 {{ size(current.amount) }}
        · 逻辑大小 {{ size(current.logical) }}
      </p>
      <div ref="list" class="entry-list" :aria-busy="busy">
        <div v-for="row in rows" :key="row.key || row.id" class="entry">
          <button class="file-row file-columns" :disabled="!row.id || busy" :title="row.path"
            @click="row.key || row.folder ? show(row.id) : reveal(row.id)">
            <Mark v-if="row.key" :kind="row.source"/><Folder v-else-if="row.folder" :size="19"/>
            <File v-else :size="18"/>
            <span class="truncate">{{ row.name }}
              <small v-if="row.key || largest" class="truncate">{{ row.path }}</small>
              <small v-if="row.id && !row.duplicate" class="truncate">
                {{ row.files.toLocaleString() }} 个文件 · {{ when(row.modified) }} · 逻辑 {{ size(row.logical) }}
              </small>
            </span>
            <span v-if="row.risk" class="risk-label" :class="'risk-' + row.risk"
              :title="risk[row.risk].note">{{ (row.folder || row.key) && row.risk === 'safe' ? '含安全项' : risk[row.risk].title }}</span>
            <b v-if="row.duplicate">已计入<small>查看目录</small></b>
            <b v-else>{{ row.id ? size(row.amount) : '—' }}<small v-if="row.state">{{ row.state }}</small></b>
            <ChevronRight v-if="row.key || row.folder" :size="14"/>
          </button>
          <button v-if="row.id" class="finder" title="在 Finder 中显示" :aria-label="'在 Finder 中显示 ' + row.name"
            @click="reveal(row.id)"><FolderSearch :size="16"/></button>
        </div>
        <div v-if="!busy && !rows.length" class="empty">此处没有可显示的项目</div>
      </div>
      <Pager :offset="offset" :more="data.more" :length="rows.length" @load="load"/>
      <p class="quiet-note"><ShieldCheck :size="15"/>按分配块估算占用，硬链接只计一次。自选目录仅供查看。</p>
    </template>
  </section>
  <section v-else class="disk-view">
    <DiskShortcut compact @open="openVolume"/>
    <p class="quiet-note">整盘扫描只在本机统计文件信息，可随时取消。</p>
  </section>
</template>

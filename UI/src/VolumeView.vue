<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronRight, HardDrive, LockKeyhole, ScanLine } from '@lucide/vue'
import { diskProgress as progress, diskQueued, diskReport as disk, moving, progress as quickProgress, quick, releaseDisk, report, volume } from './library'
import { size, total, type DiskCategory, type DiskTopic, type MoveOutcome } from './model'
import { categories, topics, type DiskLanding } from './volume'
import Mark from './Mark.vue'
import DiskFiles from './DiskFiles.vue'
import CleanupResult from './CleanupResult.vue'

const props = defineProps<{ landing: DiskLanding }>()
defineEmits<{ quick: [], agent: [], apps: [], history: [], safe: [] }>()
const tabs = [
  ['usage', '空间分布'], ['cleanup', '整盘清理'], ['folders', '目录'], ['largest', '大文件'],
] as const
const initial = typeof props.landing === 'string' ? props.landing : 'usage'
const section = ref<typeof tabs[number][0]>(initial in topics ? 'cleanup' : initial as typeof tabs[number][0])
const topic = ref<DiskTopic | ''>(initial in topics ? initial as DiskTopic : '')
const category = ref<DiskCategory | ''>(typeof props.landing === 'string' ? '' : props.landing.category)
const outcome = ref<MoveOutcome>()
const used = computed(() => volume.value ? volume.value.total - volume.value.free : 0)
const remaining = computed(() => used.value - (disk.value?.amount ?? 0))
const reading = computed(() => disk.value?.categories.find(row => row.id === category.value))
const reviewing = computed(() => disk.value?.topics.find(row => row.id === topic.value))
const listing = computed(() => section.value === 'folders' || section.value === 'largest' || !!category.value || !!topic.value)
const view = ref<HTMLElement>()

function select(key: typeof section.value, area: DiskCategory | '' = '', review: DiskTopic | '' = '') {
  if (moving.value) return
  section.value = key
  category.value = area
  topic.value = review
  view.value?.closest('.workspace')?.scrollTo(0, 0)
  view.value?.closest('.content')?.scrollTo(0, 0)
}
function completed(result: MoveOutcome) {
  outcome.value = result
  if ((topic.value && !reviewing.value) || (category.value && !reading.value)) select(section.value)
  view.value?.closest('.workspace')?.scrollTo(0, 0)
}
watch(progress, (next, old) => {
  if (next && !old) outcome.value = undefined
})
watch(() => disk.value?.when, () => {
  if ((topic.value && !reviewing.value) || (category.value && !reading.value)) select(section.value)
})
</script>

<template>
  <section ref="view" class="volume-view" aria-label="启动磁盘管理">
    <div class="section-heading volume-head">
      <h2 class="with-mark"><Mark kind="drive"/>启动磁盘</h2>
      <span v-if="volume" class="volume-free">可用 <b>{{ size(volume.free) }}</b> / {{ size(volume.total) }}</span>
      <button v-if="report" class="link-button" :disabled="moving || !!progress" @click="$emit('quick')">
        快速扫描范围<ChevronRight :size="13"/>
      </button>
    </div>
    <div v-if="volume" class="volume-meter" role="img" :aria-label="'已使用 ' + size(used) + '，总容量 ' + size(volume.total)">
      <template v-if="disk && !progress && remaining >= 0">
        <span v-for="row in disk.categories" :key="row.id" :title="categories[row.id].title + ' · ' + size(row.amount)"
          :style="{ width: 100 * row.amount / volume.total + '%', background: categories[row.id].tone }"/>
        <span v-if="disk.transferred" class="volume-trashed" :style="{ width: 100 * disk.transferred / volume.total + '%' }"/>
        <span v-if="remaining" class="volume-unread" :style="{ width: 100 * remaining / volume.total + '%' }"/>
      </template>
      <span v-else :style="{ width: 100 * used / volume.total + '%', background: 'var(--blue)' }"/>
    </div>
    <div v-if="progress" class="volume-scanning">
      <div v-if="volume" class="volume-stat">磁盘已用 {{ size(used) }} · {{ Math.round(100 * used / volume.total) }}%</div>
      <div class="scan-heading" role="status">
        <span class="volume-icon"><ScanLine :size="21"/></span>
        <div>
          <h3 v-if="diskQueued">快速扫描结束后将自动开始整盘扫描</h3>
          <h3 v-else-if="progress.phase === 'index'">正在整理目录和大文件索引</h3>
          <h3 v-else>正在扫描{{ progress.label === '正在准备' ? '启动磁盘' : progress.label }}</h3>
          <span>已检查 {{ (quickProgress ?? progress).files.toLocaleString() }} 个文件</span>
        </div>
        <strong>{{ size((quickProgress ?? progress).bytes) }}</strong>
      </div>
      <div v-if="progress.phase" class="volume-stat">
        <span>用时 {{ Math.floor(progress.elapsed ?? 0) }} 秒</span>
        <span v-if="progress.speed && progress.phase === 'scan'">平均 {{ progress.speed.toLocaleString() }} 个文件/秒</span>
        <span>跳过 {{ (progress.skipped ?? 0).toLocaleString() }} 项</span>
      </div>
      <p class="scan-caption">仅读取本机文件信息，可切换页面或取消。统计完成后可核对清理。</p>
      <div v-if="progress.categories?.length" class="live-breakdown" aria-label="已统计的空间分布">
        <div v-for="row in progress.categories" :key="row.id" class="live-row" :style="{ '--tone': categories[row.id].tone }">
          <span class="volume-icon"><component :is="categories[row.id].icon" :size="17"/></span>
          <span class="volume-name">{{ categories[row.id].title }}<small>{{ row.count.toLocaleString() }} 个文件</small></span>
          <span class="volume-bar"><i :style="{ width: 100 * row.amount / (progress.bytes || 1) + '%' }"/></span>
          <b>{{ size(row.amount) }}</b>
        </div>
      </div>
    </div>
    <template v-else-if="disk">
      <div class="volume-stat">
        <span v-if="volume">已用 {{ size(used) }}</span>
        <span>已归类 {{ size(disk.amount) }}</span>
        <details class="volume-help">
          <summary>{{ disk.complete ? '统计说明' : '部分未读' }}{{ total(disk.skips) ? ' · 跳过 ' + total(disk.skips).toLocaleString() + ' 项' : '' }}</summary>
          <div>
            <p v-if="remaining > 0">还有 {{ size(remaining) }} 未单独归类，可能包括快照、其他卷的共享空间、文件系统开销或未获权限的目录。</p>
            <p v-else-if="remaining < 0">文件合计高于磁盘已用量。共享存储块或扫描后发生的写入会影响估算，容量条按系统已用量显示。</p>
            <p>按已分配的磁盘块统计，硬链接只计一次。仅读取本机启动磁盘，跳过外接卷、链接和云端占位。</p>
            <p v-if="disk.skips['没有读取权限']">如需扩大范围，可在「系统设置 → 隐私与安全性 → 完全磁盘访问权限」允许 AgentDisk，重新打开后再扫描。</p>
            <span v-for="(n, name) in disk.skips" :key="name">{{ name }} {{ n.toLocaleString() }}</span>
            <p>本次扫描用时 {{ disk.seconds }} 秒。临时索引约 {{ size(disk.indexBytes) }}，关闭报告或退出后释放。
              <button class="link-button" :disabled="moving" @click="releaseDisk">关闭整盘报告</button>
            </p>
          </div>
        </details>
      </div>
      <CleanupResult v-if="outcome" :result="outcome" @dismiss="outcome = undefined" @history="$emit('history')"/>
      <div class="volume-tabs section-heading">
        <div class="tab-group" role="group" aria-label="整盘视图">
          <button v-for="[key, label] in tabs" :key="key" :aria-pressed="key === section"
            :disabled="moving" @click="select(key)">{{ label }}</button>
        </div>
        <button v-if="section === 'usage' && !listing && disk.topics.length" class="link-button" @click="select('cleanup')">
          {{ disk.topics.length }} 类文件可核对<ChevronRight :size="13"/>
        </button>
      </div>
      <DiskFiles v-if="listing" :key="section + topic + category + disk.when" :topic="topic" :category="category"
        :folders="section === 'folders'" :reading="reading || reviewing" @back="select(section)"
        @agent="$emit('agent')" @apps="$emit('apps')" @safe="$emit('safe')" @complete="completed"/>
      <div v-else-if="section === 'usage'" class="volume-breakdown">
        <button v-for="row in disk.categories" :key="row.id" class="volume-row" :data-area="row.id"
          :style="{ '--tone': categories[row.id].tone }" @click="select('usage', row.id)">
          <span class="volume-icon"><component :is="categories[row.id].icon" :size="18"/></span>
          <span class="volume-name">{{ categories[row.id].title }}
            <small>{{ row.count.toLocaleString() }} 个文件</small>
          </span>
          <span class="volume-bar"><i :style="{ width: 100 * row.amount / (disk.amount || 1) + '%' }"/></span>
          <span class="volume-number"><b>{{ size(row.amount) }}</b>
            <small v-if="row.id === 'agent'">专项清理</small>
            <small v-else-if="row.id === 'apps'">应用管理</small>
            <small v-else-if="row.id === 'cache' && quick?.shared && !row.selectable" class="available">查看可重建缓存</small>
            <small v-else-if="row.selectable" class="available">可手选 {{ size(row.selectable) }}</small>
            <small v-else>仅查看</small>
          </span>
          <ChevronRight :size="15"/>
        </button>
        <div v-if="disk.transferred" class="volume-row volume-static">
          <span class="volume-icon"><HardDrive :size="17"/></span>
          <span class="volume-name">本次移入废纸篓<small>重扫后更新实际位置</small></span>
          <span/><b>{{ size(disk.transferred) }}</b>
        </div>
        <div v-if="remaining > 0" class="volume-row volume-static">
          <span class="volume-icon"><LockKeyhole :size="17"/></span>
          <span class="volume-name">未单独归类<small>快照、系统开销或无法读取的部分</small></span>
          <span/><b>{{ size(remaining) }}</b>
        </div>
        <p v-if="!disk.categories.length" class="secondary empty">没有可显示的文件，请检查读取权限。</p>
      </div>
      <div v-else class="volume-breakdown">
        <p class="volume-context">仅列出可手动核对的文件。按占用从大到小排列，不会自动勾选。</p>
        <button v-for="row in disk.topics" :key="row.id" class="volume-row volume-topic" :data-topic="row.id"
          :style="{ '--tone': topics[row.id].tone }" @click="select('cleanup', '', row.id)">
          <span class="volume-icon"><component :is="topics[row.id].icon" :size="18"/></span>
          <span class="volume-name">{{ topics[row.id].title }}<small>{{ topics[row.id].note }}</small></span>
          <span class="volume-number"><b>{{ size(row.amount) }}</b><small>{{ row.count.toLocaleString() }} 个文件</small></span>
          <ChevronRight :size="15"/>
        </button>
        <p v-if="!disk.topics.length" class="secondary empty">本次没有可手选的文件</p>
        <div class="volume-more">
          <button v-if="report && quick?.shared" class="link-button" @click="$emit('safe')">可重建缓存 {{ size(quick.shared.amount) }}<ChevronRight :size="14"/></button>
          <button v-if="report" class="link-button" @click="$emit('agent')">Agent 专项清理<ChevronRight :size="14"/></button>
          <button v-if="report" class="link-button" @click="$emit('apps')">应用管理<ChevronRight :size="14"/></button>
        </div>
      </div>
    </template>
  </section>
</template>

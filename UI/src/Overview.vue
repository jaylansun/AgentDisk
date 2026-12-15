<script setup lang="ts">
import { computed, ref } from 'vue'
import { BrushCleaning, ChevronDown, ChevronRight, ScanLine } from '@lucide/vue'
import { change, distribution, size, sourceKeys, sources, total, when, type CleanupTab, type Scope } from './model'
import { eligible, last, progress, report, scan, volume } from './library'
import Mark from './Mark.vue'
import StorageRing from './StorageRing.vue'
import Sparkline from './Sparkline.vue'

const emit = defineEmits<{ disk: [scope: Scope], sessions: [scope: Scope], cleanup: [tab: CleanupTab] }>()
const period = ref(7)
const highlighted = ref<string>()
const data = computed(() => report.value ?? last.value)
const parts = computed(() => distribution(volume.value, data.value))
const samples = computed(() => {
  const r = report.value
  if (!r) return []
  return period.value === 0 ? r.samples.slice(-2) : r.samples.filter(x => x.when >= r.when - period.value * 86400)
})
const rows = computed(() => sourceKeys.map(key => {
  const trend = samples.value.map(x => x.sizes[key])
  const amount = data.value?.sizes[key] ?? 0
  const growth = trend.length > 1 ? amount - trend[0] : undefined
  return { ...sources[key], key, amount, trend, growth }
}).sort((a, b) => (b.growth ?? b.amount) - (a.growth ?? a.amount)))
function inspect(key: string) {
  emit('disk', key === 'codex' || key === 'claude' ? key : 'all')
}
</script>

<template>
  <div class="overview">
    <section v-if="volume" class="volume" aria-label="磁盘空间分布">
      <StorageRing :distribution="parts" :capacity="volume.total" :used="volume.total - volume.free"
        :highlight="highlighted" @choose="inspect"/>
      <div class="volume-info">
        <button class="drive" @click="inspect('all')">
          <Mark kind="drive"/><span>启动磁盘</span><ChevronRight :size="16"/>
        </button>
        <p class="capacity"><strong>{{ size(volume.free) }}</strong> 可用，共 {{ size(volume.total) }}</p>
        <div class="legend">
          <button v-for="part in parts.slice(0,-1)" :key="part.id" @mouseenter="highlighted = part.id"
            @focus="highlighted = part.id" @mouseleave="highlighted = undefined" @blur="highlighted = undefined"
            @click="inspect(part.id)">
            <i class="dot" :style="{ background: 'var(--'+part.color+')' }"></i>
            <span>{{ part.label }}</span><strong>{{ size(part.amount) }}</strong>
          </button>
        </div>
        <div v-if="report" class="cleanup-entry">
          <button class="pill primary" @click="emit('cleanup', 'files')"><BrushCleaning :size="15"/>清理空间</button>
          <button v-if="eligible.tasks" class="link-button" @click="emit('cleanup', 'tasks')">
            旧任务待核对 {{ size(eligible.tasks) }}<ChevronRight :size="13"/>
          </button>
          <button v-else class="link-button" @click="emit('cleanup', 'agent')">Agent 建议<ChevronRight :size="13"/></button>
        </div>
      </div>
    </section>
    <p v-else class="quiet-note">正在读取启动磁盘容量，读数不可用时仍可查看扫描结果。</p>
    <section v-if="data" class="source-summary" aria-label="Agent 数据增长">
      <div class="section-heading">
        <h2>已扫描 <span>{{ size(total(data.sizes)) }}</span></h2>
        <label v-if="report && report.complete" class="select-glass">
          <select v-model.number="period" aria-label="对比范围">
            <option :value="7">近 7 天</option>
            <option :value="3">近 3 天</option>
            <option :value="0">上次扫描</option>
          </select><ChevronDown :size="13"/>
        </label>
      </div>
      <p class="baseline secondary">
        <template v-if="!report">上次报告 {{ when(data.when) }}，完成扫描后可查看详情</template>
        <template v-else-if="!data.complete">部分目录未读，本次不比较增长</template>
        <template v-else-if="samples.length < 2">已建立基线，等待相同范围的下次扫描</template>
        <template v-else>与 {{ when(samples[0].when, true) }} 比较 · {{ samples.length }} 次完整扫描</template>
      </p>
      <div class="source-line col-labels" aria-hidden="true">
        <span>来源</span><span>变化趋势</span><span>净增长</span><span>占用空间</span>
      </div>
      <button v-for="row in rows" :key="row.key" class="source-line source-row"
        :disabled="!report" @click="row.key === 'shared' ? inspect('all') : $emit('sessions', row.key)">
        <span class="with-mark">
          <Mark :kind="row.key"/>
          <span class="name">{{ row.key === 'shared' ? '其他已扫描' : row.label }}
            <small>{{ row.key === 'shared' ? '自选目录与硬链接' : data.counts[row.key] + ' 个会话' }}</small>
          </span>
        </span>
        <Sparkline v-if="row.trend.length > 1" :trend="row.trend" :color="row.color"/>
        <span v-else class="secondary">—</span>
        <span class="change">{{ row.growth !== undefined ? change(row.growth) : '—' }}</span>
        <b>{{ size(row.amount) }}</b><ChevronRight class="chevron" :size="15"/>
      </button>
    </section>
    <div v-else class="empty startup">
      <ScanLine/>
      <template v-if="progress">
        <h3>{{ progress.label }}</h3>
        <p>已读取 {{ progress.files.toLocaleString() }} 个文件 · {{ size(progress.bytes) }}</p>
        <p class="secondary">首次扫描只读取文件元数据</p>
      </template>
      <button v-else class="pill primary" @click="scan()">扫描本机 Agent 目录</button>
    </div>
  </div>
</template>

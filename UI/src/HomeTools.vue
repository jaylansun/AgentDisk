<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowUpRight, Check, ChevronDown, ChevronRight, HardDrive, Target, TrendingUp, X } from '@lucide/vue'
import { change, size, when, type Growth } from './model'
import { changes, diskReport, eligible, findingProjects, findProjects, projects, snapshot, volume } from './library'
import { goalGiB, goalStart, goalMoved, GIB, plan, type Action } from './goals'
import type { DiskLanding } from './volume'

const props = defineProps<{ disabled: boolean }>()
const emit = defineEmits<{ action: [item: Action], growth: [item: Growth], volume: [target: DiskLanding] }>()
const history = ref(false)
const first = computed(() => changes.value?.rows[0])
const labels = { root: '快速扫描', task: 'Codex 任务', project: '项目生成目录', build: '项目',
  volume: '整盘分类', personal: '常用目录', app: '应用' }
const tiers = ['安全', '需核对', '手动选择']
const opened = computed(() => goalStart.value !== undefined)
const valid = computed(() => typeof goalGiB.value === 'number' && goalGiB.value >= .01 && goalGiB.value <= 100000)
const free = computed(() => goalStart.value == null || !volume.value ? undefined : volume.value.free - goalStart.value)
// A transfer and a simultaneous free-space increase may describe the same bytes.
// Do not stack them or suggest more files once the requested volume was moved.
const wanted = computed(() => Math.round(Number(goalGiB.value) * GIB))
const target = computed(() => Math.max(0, wanted.value - Math.max(goalMoved.value, free.value ?? 0)))
const result = computed(() => plan(target.value, eligible.value, diskReport.value, projects.value))
const manual = computed(() => plan(Infinity, eligible.value, diskReport.value, projects.value).steps
  .reduce((sum, item) => sum + (item.tier ? item.amount : 0), 0))
function toggle() {
  goalMoved.value = 0
  goalStart.value = opened.value ? undefined : volume.value?.free ?? null
  if (opened.value) history.value = false
}
function range(row: Growth) {
  const start = when(row.since), end = when(row.when)
  return start === end ? start + ' · 1 分钟内' : start + ' 至 ' + end
}
watch([opened, snapshot, diskReport, () => props.disabled], () => {
  if (opened.value && snapshot.value && !props.disabled && !projects.value) void findProjects()
}, { immediate: true })
</script>

<template>
  <section class="home-tools" aria-label="空间变化和清理目标">
    <div class="goal-line">
      <button class="change-title" :aria-expanded="history" :disabled="disabled" @click="history = !history">
        <TrendingUp :size="17"/>
        <span class="truncate">{{ first ? '最近变化 · ' + first.name : '最近变化' }}</span>
        <b v-if="first" :class="{ spike: first.spike }">{{ change(first.delta) }}</b>
        <small v-else>{{ changes?.baselines ? '已记录 ' + changes.baselines + ' 个位置' : '等待可比较的扫描' }}</small>
        <ChevronDown :size="13"/>
      </button>
      <div class="goal-entry">
        <small v-if="manual && !opened">另有 <b>{{ size(manual) }}</b> 可核对</small>
        <button class="inspect-button goal-toggle" :disabled="disabled" :aria-expanded="opened" @click="toggle">
          <X v-if="opened" :size="14"/><Target v-else :size="15"/>{{ opened ? '结束目标' : '目标清理' }}
        </button>
      </div>
    </div>
    <div v-if="history" class="growth-panel">
      <p v-if="!first">还没有可比较的变化。下一次扫描后，这里会显示同一位置的占用差值。</p>
      <p v-else>按增长量排序。目录可能互相包含，不能直接相加。增长只说明文件位置，无法确定写入它的程序。</p>
      <p v-if="changes && !changes.complete">部分范围未能读取，仅比较可核实的项目。</p>
      <p>{{ changes?.enabled ? '已开启跟踪，已测量 ' + changes.watched + ' 个位置。' : '如需在运行时跟踪常用目录，可在设置中开启。' }}</p>
      <button v-for="(row, i) in changes?.rows" :key="i" class="goal-row"
        :disabled="disabled" @click="emit('growth', row)">
        <span><strong class="truncate" :title="row.name">{{ row.name }}</strong>
          <small>{{ labels[row.kind] }} · {{ range(row) }} · 现占 {{ size(row.amount) }}</small>
        </span>
        <b :class="{ spike: row.spike }">{{ change(row.delta) }}</b>
        <ArrowUpRight :size="14"/>
      </button>
    </div>

    <div v-if="opened" class="goal-body">
      <div class="goal-input">
        <label>想腾出 <input type="number" aria-label="目标容量 GiB" min="0.01" max="100000" step="0.01" v-model.number="goalGiB"> GiB</label>
        <div class="tab-group" role="group" aria-label="常用目标">
          <button v-for="n in [5,10,20]" :key="n" :aria-pressed="goalGiB === n" @click="goalGiB = n">{{ n }} GiB</button>
        </div>
      </div>
      <p v-if="!valid">请填入 0.01 到 100000 GiB 的目标。</p>
      <template v-else>
        <div class="goal-summary" role="status">
          <span v-if="free != null && free >= wanted"><Check :size="15"/>当前可用空间增量已达到目标</span>
          <span v-else-if="target === 0"><Check :size="15"/>已移入目标容量，暂停推荐</span>
          <span v-else-if="findingProjects">正在核对项目占用…</span>
          <span v-else>可核对 <b>{{ size(result.amount) }}</b>
            <template v-if="result.shortage"> · 还差 <b>{{ size(result.shortage) }}</b></template>
            <template v-else> · 估算可覆盖目标</template>
          </span>
          <small><template v-if="goalMoved">累计移入 {{ size(goalMoved) }} · </template>
            <template v-if="free != null">可用空间变化 {{ change(free) }}</template></small>
        </div>
        <p v-if="!target && (free ?? 0) < wanted">移入废纸篓的文件仍会占用磁盘，请先核对废纸篓中的内容。AgentDisk 不会自动清空。</p>
        <p v-if="target">从低风险开始核对，未预选任何文件。移入废纸篓后可用空间可能不变。</p>
        <button v-for="item in result.steps" :key="item.action" class="goal-row" :disabled="disabled"
          @click="emit('action', item.action)">
          <span><strong>{{ item.title }}</strong><small>{{ item.note }}</small></span>
          <span class="risk-label" :class="['risk-safe','risk-caution','risk-danger'][item.tier]">{{ tiers[item.tier] }}</span>
          <b>{{ size(item.amount) }}</b><ChevronRight :size="15"/>
        </button>
        <div class="goal-extra" v-if="result.shortage && !findingProjects">
          <button v-if="!diskReport" class="link-button" :disabled="disabled" @click="emit('volume', 'cleanup')">
            <HardDrive :size="15"/>扫描整盘补充清单
          </button>
          <button v-else class="link-button" :disabled="disabled" @click="emit('volume', 'largest')">核对其他大文件</button>
          <button class="link-button" :disabled="disabled" @click="emit('action', 'projects')">管理开发项目</button>
        </div>
      </template>
    </div>
  </section>
</template>

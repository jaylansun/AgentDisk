<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowLeft, ChevronRight, FolderSearch, LockKeyhole } from '@lucide/vue'
import { size, sources, type CleanupSource, type Entry, type PictureKind, type PictureSummary, type Purpose, type Source, type Subset } from './model'
import { purposes } from './insights'
import { reveal, usePage } from './library'
import { risk } from './risk'
import Pager from './Pager.vue'

const props = defineProps<{ rows: Purpose[], source: CleanupSource, start?: Purpose, pictures: PictureSummary }>()
const emit = defineEmits<{ tasks: [], sessions: [source: Source, subset: Subset], pictures: [kind: PictureKind] }>()
const current = ref(props.start)
const breakdown = computed(() => props.rows.filter(r => props.source === 'all' || props.source === r.source))
const total = computed(() => breakdown.value.reduce((n, r) => n + r.amount, 0))
const { data, busy, load, offset } = usePage<Entry>('items', () => current.value
  ? { category: current.value.source + '/' + current.value.family, parent: '', group: '', largest: false, descending: true } : undefined)
</script>

<template>
  <section class="space-usage" aria-label="按用途查看占用">
    <template v-if="!current">
      <div class="allocation-caption">
        <strong>已扫描 {{ size(total) }}</strong><span>每个文件只计一次</span>
      </div>
      <div class="allocation-strip" aria-hidden="true">
        <span v-for="item in breakdown" :key="item.source + item.family"
          :style="{ flexGrow: item.amount, background: 'var(--' + purposes[item.family][2] + ')' }"/>
      </div>
      <button v-for="item in breakdown" :key="item.source + item.family" class="allocation-row"
        :data-family="item.family" @click="current = item">
        <i :style="{ background: 'var(--' + purposes[item.family][2] + ')' }"/>
        <span>{{ purposes[item.family][0] }}<small>{{ sources[item.source].label }} · {{ item.count.toLocaleString() }} 个文件</small></span>
        <span class="ratio">{{ total ? (100 * item.amount / total).toFixed(1) : '0' }}%</span>
        <b>{{ size(item.amount) }}</b>
        <ChevronRight :size="15"/>
      </button>
      <p class="empty" v-if="!breakdown.length">此来源没有可统计的文件</p>
    </template>
    <template v-else>
      <div class="subhead">
        <button class="link-button" @click="current = undefined"><ArrowLeft :size="15"/>空间去向</button>
        <h3>{{ purposes[current.family][0] }} · {{ size(current.amount) }}</h3>
        <button v-if="current.family === 'working' && pictures.frames.count" class="link-button"
          @click="emit('pictures', 'frames')">预览连续图片</button>
        <button v-if="current.family === 'generated' && pictures.generated.count" class="link-button"
          @click="emit('pictures', 'generated')">预览生成图片</button>
        <button v-if="current.family === 'working'" class="link-button" @click="emit('tasks')">按任务查看</button>
        <button v-if="current.family === 'archives' || current.family === 'sessions'" class="link-button"
          @click="emit('sessions', current.source, current.family === 'archives' ? 'archived' : '')">
          {{ current.family === 'archives' ? '查看归档会话' : '按会话查看' }}
        </button>
      </div>
      <p class="context-note"><LockKeyhole :size="15"/>{{ purposes[current.family][1] }}</p>
      <p v-if="current.old" class="secondary">其中 {{ size(current.old) }} 已超过 30 天未写入</p>
      <p v-if="busy" role="status">正在读取文件列表…</p>
      <div v-for="row in data.rows" :key="row.id" class="purpose-file entry file-columns">
        <span class="selectable">{{ row.name }}<small :title="row.path">{{ row.path }}</small></span>
        <span v-if="row.risk && row.risk !== 'mixed'" class="risk-label" :class="'risk-' + row.risk">{{ risk[row.risk].title }}</span>
        <b>{{ size(row.amount) }}</b>
        <button class="finder" :aria-label="'在 Finder 中查看 ' + row.name" @click="reveal(row.id)">
          <FolderSearch :size="16"/>
        </button>
      </div>
      <Pager :offset="offset" :length="data.rows.length" :more="data.more" @load="load"/>
    </template>
  </section>
</template>

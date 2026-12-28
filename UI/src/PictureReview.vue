<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowReactive, shallowRef, watch } from 'vue'
import { ArrowLeft, ChevronRight, FolderSearch, Grid2X2, LockKeyhole, ShieldCheck, ZoomIn } from '@lucide/vue'
import { size, when, type PictureGroup, type PictureKind, type PictureSample, type PictureSelection, type PictureSummary } from './model'
import { call, moving, reveal, scanning, snapshot } from './library'
import FrameGallery from './FrameGallery.vue'
import PictureViewer from './PictureViewer.vue'
import Pager from './Pager.vue'

type Page = { token: string, rows: PictureGroup[], count: number, pageSize: number, more: boolean }
const props = defineProps<{ kind: PictureKind, summary: PictureSummary }>()
const emit = defineEmits<{ back: [] }>()
const selected = defineModel<PictureSelection>()
const frames = props.kind === 'frames'
const scan = snapshot.value
const page = shallowRef<Page>()
const samples = shallowReactive(new Map<string, PictureSample[]>())
const browsing = ref(false)
const viewer = ref<InstanceType<typeof PictureViewer>>()
const top = ref<HTMLElement>()
const expanded = ref('')
const offset = ref(0)
const loading = ref(false)
const busy = computed(() => loading.value || moving.value || scanning.value)
let revision = 0

function release(token?: string) {
  if (token && scan === snapshot.value && !scanning.value) void call('releasePictures', { snapshot: scan, page: token })
}

async function preview(row: PictureGroup, ticket: number) {
  const images: PictureSample[] = []
  for (const index of row.samples) {
    if (ticket !== revision || scan !== snapshot.value || scanning.value || moving.value) return
    const image = await call<PictureSample>('pictureThumbnail', {
      snapshot: scan, page: page.value?.token, id: row.id, index, large: false,
    })
    if (ticket !== revision) return
    images.push(image ?? { reason: '预览已失效，请重新打开' })
    samples.set(row.id, [...images])
  }
}

function expand(row: PictureGroup) {
  if (busy.value) return
  selected.value = undefined
  browsing.value = false
  samples.clear()
  const ticket = ++revision
  expanded.value = expanded.value === row.id ? '' : row.id
  if (expanded.value) void preview(row, ticket)
}

async function load(start: number) {
  if (busy.value || selected.value) return
  const ticket = ++revision
  loading.value = true
  browsing.value = false
  samples.clear()
  expanded.value = ''
  page.value = undefined
  const result = await call<Page>('picturePage', { snapshot: scan, category: props.kind, offset: start })
  if (ticket !== revision) { release(result?.token); return }
  loading.value = false
  if (!result) return
  page.value = result
  offset.value = start
  await nextTick()
  if (ticket !== revision) return
  top.value?.closest('.workspace')?.scrollTo(0, 0)
  top.value?.scrollIntoView({ block: 'nearest' })
  if (frames) {
    if (result.rows.length) expand(result.rows[0])
  } else await fillGallery(result, ticket)
}

async function fillGallery(value: Page, ticket: number) {
  // Keep a single small decode in flight and discard late replies on navigation.
  for (const row of value.rows) {
    if (ticket !== revision || scanning.value || moving.value) return
    if (!samples.has(row.id)) await preview(row, ticket)
  }
}

// An early selection may have paused the remaining decodes. Resume after a
// cancelled system confirmation, only for the same still-visible gallery.
watch(moving, active => {
  if (!frames && page.value && !scanning.value) {
    if (active) revision++
    else if (snapshot.value === scan) void fillGallery(page.value, revision)
  }
})

function ready(row: PictureGroup) {
  const images = samples.get(row.id)
  return !row.reason && images?.length === row.samples.length && images.every(s => !!s.src)
}

function select(row: PictureGroup) {
  if (!page.value || busy.value || !ready(row)) return
  const ids = new Set(frames && !selected.value?.ids.includes(row.id) ? [] : selected.value?.ids)
  if (!ids.delete(row.id)) ids.add(row.id)
  const rows = page.value.rows.filter(r => ids.has(r.id))
  selected.value = ids.size ? {
    ids: [...ids], page: page.value.token,
    count: rows.reduce((n, r) => n + r.count, 0), amount: rows.reduce((n, r) => n + r.amount, 0),
  } : undefined
}

onBeforeUnmount(() => {
  revision++
  release(page.value?.token)
  samples.clear()
})
void load(0)
</script>

<template>
  <section class="picture-review" :aria-label="frames ? '连续图片' : '生成图片'">
    <div ref="top" class="subhead">
      <button class="link-button" :disabled="moving" @click="emit('back')"><ArrowLeft :size="15"/>清理建议</button>
      <h3>{{ frames ? '连续图片' : 'AI 生成图片' }} · {{ size(summary[kind].amount) }}</h3>
      <span>{{ frames ? summary.frames.groups + ' 组 · ' : '' }}{{ summary[kind].count.toLocaleString() }} 张</span>
    </div>
    <p class="context-note">
      <ShieldCheck :size="16"/>
      <span v-if="frames">
        可逐组核对 {{ size(summary.frames.reviewable) }}<template v-if="summary.frames.reviewable < summary.frames.amount">，仅供预览 {{ size(summary.frames.amount - summary.frames.reviewable) }}</template>。
        点图片逐帧查看，确认整组都不再需要后再勾选。
      </span>
      <span v-else>仅在本机预览。原图可能是唯一副本，移走后会话中的图片链接可能失效。</span>
    </p>
    <p v-if="summary.limited" class="secondary">图片索引已达上限，本次仅展示部分结果，暂停移除。</p>
    <p v-if="loading" role="status" class="secondary">正在载入图片列表…</p>
    <template v-if="page">
      <div :class="frames ? 'frame-list' : 'generated-gallery'">
        <article v-for="row in page.rows" :key="row.id" :class="{
          'picture-group': true, expanded: expanded === row.id, chosen: selected?.ids.includes(row.id),
        }">
          <div v-if="frames" class="frame-head">
            <button :aria-expanded="expanded === row.id" :disabled="busy" @click="expand(row)">
              <ChevronRight class="disclosure" :size="15"/>
              <span class="frame-info">
                <b class="truncate" :title="row.name">{{ row.name }}</b>
                <small class="frame-context" :title="row.folder">
                  <span class="truncate">{{ row.task }}</span><time :title="when(row.modified, true)">{{ when(row.modified) }} 写入</time>
                </small>
              </span>
              <span v-if="row.reason" class="frame-state"><LockKeyhole :size="12"/>仅预览</span>
              <span class="frame-size">{{ size(row.amount) }}<small>{{ row.count.toLocaleString() }} 张</small></span>
            </button>
            <button class="finder" :aria-label="'定位图片组 ' + row.name" @click="reveal(row.reveal)"><FolderSearch :size="16"/></button>
          </div>
          <template v-if="!frames || expanded === row.id">
            <div v-if="frames && !browsing" class="frame-toolbar">
              <span>抽样预览</span>
              <button class="link-button frame-browse" :disabled="busy || samples.get(row.id)?.length !== row.samples.length"
                @click="browsing = true"><Grid2X2 :size="14"/>查看全部 {{ row.count.toLocaleString() }} 张</button>
            </div>
            <FrameGallery v-if="frames && browsing" :row="row" :page="page.token" :samples="samples.get(row.id) ?? []"
              @close="browsing = false" @show="viewer?.show(row, $event)"/>
            <div v-else class="sample-strip">
              <button v-for="(index, i) in row.samples" :key="index" class="picture-sample"
                :aria-label="'放大查看 ' + row.name + (frames ? ' 第 ' + (index + 1) + ' 张' : '')"
                :disabled="busy || !samples.get(row.id)?.[i]?.src"
                @click="viewer?.show(row, index)">
                <template v-if="samples.get(row.id)?.[i]?.src">
                  <img :src="samples.get(row.id)?.[i]?.src" alt="" draggable="false"/>
                  <span v-if="frames">{{ ['首帧', '中间帧', '末帧'][i] }}</span>
                  <ZoomIn :size="16"/>
                </template>
                <small v-else>{{ samples.get(row.id)?.[i]?.reason ?? '载入中…' }}</small>
              </button>
            </div>
            <div v-if="!frames" class="generated-info">
              <span class="truncate" :title="row.name">{{ row.name }}</span>
              <button class="finder" :aria-label="'定位生成图片 ' + row.name" @click="reveal(row.reveal)"><FolderSearch :size="15"/></button>
              <small :title="when(row.modified, true)">{{ when(row.modified) }} · {{ size(row.amount) }}</small>
            </div>
            <div class="picture-choice">
              <span v-if="row.reason"><LockKeyhole :size="13"/>{{ row.reason }}</span>
              <label v-else>
                <input type="checkbox" :checked="selected?.ids.includes(row.id) ?? false"
                  :disabled="busy || !ready(row)" :aria-label="(frames ? '选择整组 ' : '选择原图 ') + row.name"
                  @change="select(row)"/>
                {{ frames ? '选择整组 ' + row.count.toLocaleString() + ' 张' : '选择原图' }}
              </label>
              <small v-if="frames">
                {{ row.recent ? '近期任务 · ' : '' }}
                <button v-if="row.kept" class="link-button" :disabled="busy" @click="reveal(row.output)">
                  <FolderSearch :size="13"/>查看交付物 {{ size(row.kept) }}
                </button>
                <template v-else>未发现交付物，请确认有备份</template>
              </small>
            </div>
          </template>
        </article>
      </div>
      <div :inert="busy || !!selected">
        <Pager :offset="offset" :step="page.pageSize" :length="page.rows.length" :more="page.more" @load="load"/>
      </div>
      <PictureViewer ref="viewer" :page="page.token"/>
    </template>
  </section>
</template>

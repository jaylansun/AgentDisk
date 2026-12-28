<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { AppWindow, ArrowLeft, ChartPie, ChevronRight, FolderSearch, RefreshCw } from '@lucide/vue'
import { size, when, type Application, type AppSizes } from './model'
import { call, moving, scanning, snapshot, useInspection } from './library'
import Checklist from './Checklist.vue'
import SearchField from './SearchField.vue'

defineEmits<{ reviewed: [] }>()
const apps = shallowRef<Application[]>([])
const props = defineProps<{ focus: string }>()
const query = ref(props.focus)
watch(() => props.focus, value => { query.value = value })
const busy = ref(false)
const measuring = ref(false)
const reading = ref(false)
const footprints = shallowRef<AppSizes>()
const sizes = computed(() => new Map(footprints.value?.rows.map(r => [r.id, r])))
const pending = computed(() => apps.value.filter(app => !app.retry && app.body === undefined))
function occupied(app: Application) {
  const used = sizes.value.get(app.id)
  return used ? (used.body ?? 0) + (used.related ?? 0) : app.body ?? -1
}
function sizeLabel(app: Application) {
  const used = sizes.value.get(app.id)
  if (!used) return ''
  return '本体 ' + size(used.body) + ' · 关联 ' + (app.duplicate ? '共享' : size(used.related)) + (used.complete ? '' : ' · 部分未读')
}
const { expanded, inspecting, detail, inspect, reset } = useInspection()
const active = computed(() => apps.value.find(a => a.id === expanded.value))
function matchesQuery(app: Application) {
  return (app.name + ' ' + app.identifier).toLowerCase().includes(query.value.trim().toLowerCase())
}
const matches = computed(() => {
  const rows = apps.value.filter(matchesQuery)
  // Do not move rows under the pointer as individual packages finish.
  if (pending.value.length || measuring.value) return rows
  return rows.sort((a, b) => Number(!!b.retry) - Number(!!a.retry) || occupied(b) - occupied(a))
})
const total = computed(() => detail.value?.rows.reduce((n, row) => n + row.amount, 0))

let alive = true
function applyBodies(rows: { id: string, body: number | null }[]) {
  const byId = new Map(rows.map(r => [r.id, r.body]))
  apps.value = apps.value.map(app => byId.has(app.id) ? { ...app, body: byId.get(app.id) } : app)
}
watch([pending, busy, reading, measuring, expanded, scanning, moving], async () => {
  if (!pending.value.length || busy.value || reading.value || measuring.value || expanded.value ||
      scanning.value || moving.value) return
  const visible = query.value.trim() ? pending.value.filter(matchesQuery) : []
  const ids = (visible.length ? visible : pending.value).slice(0, 8).map(app => app.id)
  const list = apps.value
  reading.value = true
  const data = await call<{ id: string, body: number | null }[]>('appBundleSizes', { snapshot: snapshot.value, ids })
  if (alive && list === apps.value) {
    applyBodies(data?.length ? data : ids.map(id => ({ id, body: null })))
  }
  reading.value = false
})

function appName(app: Application) {
  return app.codex && !app.retry && app.name.toLowerCase() !== 'codex' ? app.name + '（含 Codex）' : app.name
}
async function refresh(force = false) {
  if (busy.value || measuring.value) return
  reset()
  footprints.value = undefined
  busy.value = true
  const list = await call<Application[]>('applications', { snapshot: snapshot.value, refresh: force })
  if (alive) apps.value = list ?? []
  busy.value = false
}
const pausing = ref(false)
function stop() {
  if (measuring.value) pausing.value = true
}
async function measure(resume = false) {
  if (busy.value) return
  if (measuring.value) return stop()
  pausing.value = false
  if (!resume) footprints.value = undefined
  measuring.value = true
  do {
    const cursor = footprints.value?.cursor || ''
    const data = await call<AppSizes>('appSizes', { snapshot: snapshot.value, cursor })
    if (!alive || !data) {
      footprints.value = undefined
      break
    }
    applyBodies(data.rows)
    footprints.value = { ...data, rows: [...(footprints.value?.rows ?? []), ...data.rows] }
  } while (footprints.value.cursor && !pausing.value)
  measuring.value = false
}
function show(app: Application) {
  void call('revealApp', { snapshot: snapshot.value, id: app.id })
}
onMounted(() => refresh())
watch(scanning, () => { stop(); reset() })
watch(expanded, id => { if (id) stop() })
onBeforeUnmount(() => { alive = false; stop() })
</script>

<template>
  <section class="review-view apps-view">
    <template v-if="!active">
      <div class="section-heading review-heading">
        <h2>{{ apps.some(a => a.retry) ? '应用与卸载残留' : '已安装的应用' }}<span>{{ matches.length }} 项</span></h2>
        <div class="project-tools">
          <button class="link-button" :disabled="busy || scanning || (measuring && pausing)" @click="measure(!!footprints?.cursor)">
            <ChartPie :size="15"/>{{ measuring ? pausing ? '正在暂停…' : '停止统计' : footprints?.cursor ? '继续统计' : '统计关联数据' }}
          </button>
          <button class="pill neutral" :disabled="busy || scanning || measuring" @click="refresh(true)"><RefreshCw :size="14"/>刷新列表</button>
        </div>
      </div>
      <p class="secondary">{{ footprints ? '按本体和已核实的关联目录合计排序。部分共享文件可能重复，不能跨应用相加。'
        : '右侧显示软件本体大小，不含缓存和其他关联数据。点击应用查看卸载选项。' }}</p>
      <p v-if="measuring || footprints?.cursor" class="context-note" role="status">
        {{ measuring ? '正在统计应用和关联数据' : '已暂停' }} · {{ footprints?.scanned ?? 0 }} / {{ footprints?.total ?? apps.length }}
      </p>
      <p v-else-if="footprints?.limited" class="context-note">部分位置暂未统计，可进入单个应用核对。</p>
      <details v-if="footprints?.leftovers.length" class="project-extra">
        <summary>可能的卸载残留 · {{ footprints.leftovers.length }} 处</summary>
        <p>曾在本机见过这些应用，本次没有找到。应用也可能已移动或暂时不可读，先在 Finder 核实。</p>
        <button v-for="row in footprints.leftovers" :key="row.id" class="goal-row"
          @click="call('revealLeftover', { snapshot, id: row.id })">
          <span><strong>{{ row.identifier }}</strong><small>{{ row.label }} · 上次见到应用 {{ when(row.last) }}</small></span>
          <b>{{ size(row.amount) }}</b><FolderSearch :size="15"/>
        </button>
      </details>
      <SearchField v-model="query" class="app-filter" label="筛选应用" placeholder="搜索应用名称或标识符"
        @submit="matches.length === 1 && !busy && inspect(matches[0].id)"/>
      <p v-if="busy" class="empty" role="status">正在读取应用列表…</p>
      <div v-else-if="!matches.length" class="empty"><AppWindow/>未找到匹配的第三方应用</div>
      <div v-for="app in matches" :key="app.id" class="entry">
        <button class="file-row app-row" :disabled="scanning" @click="inspect(app.id)">
          <img v-if="app.icon" class="mark" :src="app.icon" alt="" draggable="false">
          <AppWindow v-else :size="20"/>
          <span>{{ appName(app) }}<small>{{ app.retry ? '上次卸载有未移走的数据，点此重新检查' : app.identifier }}{{ app.release ? ' · ' + app.release : '' }}{{ app.duplicate ? ' · 存在副本' : '' }}</small>
            <small v-if="sizes.has(app.id)" class="app-related">{{ sizeLabel(app) }}</small>
          </span>
          <b v-if="sizes.has(app.id)" class="app-size" title="本体和已核实的关联数据合计">{{ sizes.get(app.id)?.complete ? size(occupied(app)) : occupied(app) > 0 ? '≥ ' + size(occupied(app)) : '—' }}</b>
          <b v-else-if="!app.retry" class="app-size" :data-ready="app.body != null"
            :title="app.body === null ? '未能完整读取软件包，可刷新列表重试' : '软件本体大小'">{{ app.body === undefined ? '统计中…' : app.body === null ? '未能统计' : size(app.body) }}</b>
          <ChevronRight :size="14"/>
        </button>
        <button v-if="!app.retry" class="finder" aria-label="在 Finder 中显示应用" @click="show(app)"><FolderSearch :size="16"/></button>
      </div>
    </template>
    <template v-else>
      <div class="section-heading review-heading">
        <button class="link-button" :disabled="moving" @click="reset"><ArrowLeft :size="15"/>全部应用</button>
        <button v-if="!active.retry" class="link-button" :disabled="moving" @click="show(active)"><FolderSearch :size="15"/>在 Finder 中显示</button>
      </div>
      <h2 class="with-mark">
        <img v-if="active.icon" class="mark" :src="active.icon" alt="" draggable="false">
        {{ appName(active) }}<span v-if="total">可选 {{ size(total) }}</span>
      </h2>
      <p v-if="!active.retry" class="secondary selectable">{{ active.identifier }} · {{ active.path }}</p>
      <details v-if="sizes.has(active.id)" class="project-extra">
        <summary>{{ sizeLabel(active) }}</summary>
        <p v-for="item in sizes.get(active.id)?.parts" :key="item.label">{{ item.label }} · {{ size(item.amount) }}</p>
      </details>
      <p v-if="active.retry" class="uninstall-note">应用已移走。这里只复查上次勾选但未成功移走的数据。请重新核对并勾选。</p>
      <p v-else-if="active.codex" class="uninstall-note">卸载本体会移走整个 {{ active.name }}.app 和随附的 Codex CLI。独立安装的 CLI、钥匙串和个人文稿会保留。</p>
      <p v-if="inspecting" class="empty" role="status">正在核对应用和关联文件…</p>
      <div v-if="detail?.blocked" class="uninstall-status">
        <span role="status">{{ detail.blocked }}<small>占用按扫描结果估算，退出后重新核对。</small></span>
        <button class="pill neutral" :disabled="scanning" @click="inspect(active.id)"><RefreshCw :size="14"/>重新检查</button>
      </div>
      <Checklist v-if="detail" :key="detail.token" :inspection="detail" :items="detail.rows" @reviewed="$emit('reviewed')">
        <p v-if="detail.rows.length && !active.codex" class="secondary">按标识符找到 {{ detail.rows.length - 1 }} 项关联数据，可逐项勾选。
          <span v-if="detail.protected.length">另有 {{ detail.protected.length }} 项受保护。</span>
          系统扩展、共享容器、钥匙串和个人文稿需另行核实。</p>
      </Checklist>
      <p v-if="active.retry && detail && !detail.rows.length && !detail.protected.length" class="secondary">上次未移走的项目已不在原位置。</p>
      <button v-if="detail && !detail.rows.length && !detail.blocked" class="pill neutral" :disabled="scanning" @click="inspect(active.id)">
        <RefreshCw :size="14"/>重新检查
      </button>
    </template>
  </section>
</template>

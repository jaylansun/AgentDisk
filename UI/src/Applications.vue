<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { AppWindow, ArrowLeft, ChevronRight, FolderSearch, RefreshCw } from '@lucide/vue'
import { size, type Application } from './model'
import { call, moving, scanning, snapshot, useInspection } from './library'
import Checklist from './Checklist.vue'
import SearchField from './SearchField.vue'

defineEmits<{ reviewed: [] }>()
const apps = shallowRef<Application[]>([])
const query = ref('')
const busy = ref(false)
const { expanded, inspecting, detail, inspect, reset } = useInspection()
const active = computed(() => apps.value.find(a => a.id === expanded.value))
const matches = computed(() => apps.value.filter(a =>
  (a.name + ' ' + a.identifier).toLowerCase().includes(query.value.trim().toLowerCase())))
const total = computed(() => detail.value?.rows.reduce((n, row) => n + row.amount, 0))

function appName(app: Application) {
  return app.codex && !app.retry && app.name.toLowerCase() !== 'codex' ? app.name + '（含 Codex）' : app.name
}
async function refresh() {
  if (busy.value) return
  reset()
  busy.value = true
  const list = await call<Application[]>('applications', { snapshot: snapshot.value })
  if (list) apps.value = list
  busy.value = false
}
function show(app: Application) {
  void call('revealApp', { snapshot: snapshot.value, id: app.id })
}
onMounted(refresh)
watch(scanning, reset)
</script>

<template>
  <section class="review-view apps-view">
    <template v-if="!active">
      <div class="section-heading review-heading">
        <h2>{{ apps.some(a => a.retry) ? '应用与卸载残留' : '已安装的应用' }}<span>{{ matches.length }} 项</span></h2>
        <button class="pill neutral" :disabled="busy || scanning" @click="refresh"><RefreshCw :size="14"/>刷新列表</button>
      </div>
      <p class="secondary">选中第三方应用，检查应用本体和关联数据。优先使用原厂卸载程序。</p>
      <SearchField v-model="query" class="app-filter" label="筛选应用" placeholder="搜索应用名称或标识符"
        @submit="matches.length === 1 && !busy && inspect(matches[0].id)"/>
      <p v-if="busy" class="empty" role="status">正在读取应用列表…</p>
      <div v-else-if="!matches.length" class="empty"><AppWindow/>未找到匹配的第三方应用</div>
      <div v-for="app in matches" :key="app.id" class="entry">
        <button class="file-row app-row" :disabled="scanning" @click="inspect(app.id)">
          <img v-if="app.icon" class="mark" :src="app.icon" alt="" draggable="false">
          <AppWindow v-else :size="20"/>
          <span>{{ appName(app) }}<small>{{ app.retry ? '上次卸载有未移走的数据，点此重新检查' : app.identifier }}{{ app.duplicate ? ' · 存在副本' : '' }}</small></span>
          <small class="version">{{ app.release }}</small><ChevronRight :size="14"/>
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

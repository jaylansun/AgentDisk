<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { Bookmark, BookmarkCheck, ChevronRight, FolderCode, FolderPlus, FolderSearch, RefreshCw, Workflow } from '@lucide/vue'
import { size, when, type Jobs, type MoveOutcome, type Project } from './model'
import { call, findProjects, findingProjects, moving, notice, progress, projectDirectories, projects,
  scanning, snapshot, useInspection, useProjectInventory } from './library'
import Checklist from './Checklist.vue'
import TaskTimeline from './TaskTimeline.vue'
import SearchField from './SearchField.vue'
import { reviewable } from './goals'

const tab = defineModel<'dev' | 'tasks' | 'jobs'>({ required: true })
const focus = defineModel<string>('focus', { required: true })
const emit = defineEmits<{ reviewed: [result: MoveOutcome], frames: [] }>()
const tabs = [['dev', '开发项目'], ['tasks', 'Codex 任务'], ['jobs', 'Agent 登记']] as const
const jobs = shallowRef<Jobs>()
const asking = ref(false)
const dock = shallowRef<{ name: string, size: string, reclaim: string }[]>()
const query = ref('')
const selected = ref<string[]>([])
const feedback = ref('')
const projectError = ref(false)
const matches = computed(() => projects.value?.rows.filter(row =>
  (!selected.value.length || selected.value.includes(row.id)) &&
  (!focus.value || row.id === focus.value) && (row.path + ' ' + row.folders.map(f => f.tool).join(' ')).toLowerCase().includes(query.value.trim().toLowerCase())) ?? [])
const { expanded, inspecting, inspect, detail, reset } = useInspection()
const pending = computed(() => (tab.value === 'dev' && findingProjects.value) || asking.value || inspecting.value)
const disabled = computed(() => pending.value || scanning.value || moving.value)
const addingDisabled = computed(() => pending.value || !!progress.value || moving.value)

function purpose(tool: string) {
  if (tool === 'Node.js') return 'Node.js 依赖'
  if (tool === 'Python') return 'Python 虚拟环境'
  return tool + ' 构建产物'
}
function restoreHint(folder: Project['folders'][number]) {
  if (folder.reason) return folder.reason
  if (folder.name === 'node_modules') return '下次使用需重装依赖'
  if (folder.name === '.venv') return '下次使用需重建环境'
  return '下次使用需重新构建'
}

function clearSelection() {
  selected.value = []
  feedback.value = ''
  projectError.value = false
  query.value = ''
  reset()
}
async function refresh() {
  if (pending.value || moving.value) return
  clearSelection()
  if (tab.value === 'dev') return findProjects()
  if (tab.value === 'jobs') {
    asking.value = true
    jobs.value = await call<Jobs>('jobs', { snapshot: snapshot.value })
    asking.value = false
  }
}
async function pin(row: Project) {
  if (disabled.value) return
  reset()
  asking.value = true
  const data = await call('pinProject', { snapshot: snapshot.value, id: row.id, saved: !row.pinned })
  asking.value = false
  if (data) await findProjects()
}
async function chooseLocation(id?: string) {
  if (addingDisabled.value) return
  const known = new Set(projects.value?.rows.map(row => row.id))
  const data = await findProjects(id ? 'forgetProjectLocation' : 'chooseProject', id)
  if (!data) {
    if (notice.value) {
      projectError.value = true
      feedback.value = notice.value
      notice.value = ''
    }
    return
  }
  clearSelection()
  focus.value = ''
  if (id) {
    feedback.value = '已移除扫描位置，项目文件未改动。常用目录中的项目仍会自动显示。'
    return
  }
  selected.value = data.matches
  const added = data.matches.filter(key => !known.has(key)).length
  feedback.value = added ? `找到 ${data.matches.length} 个项目，新增 ${added} 个。已记住这个位置。`
    : '所选项目已在列表中。已记住这个位置。'
}
async function docker() {
  if (disabled.value) return
  asking.value = true
  dock.value = await call('dockerUsage', { snapshot: snapshot.value })
  asking.value = false
}
function show(id: string) {
  void call(tab.value === 'dev' ? 'revealProject' : 'revealJob', { snapshot: snapshot.value, id })
}
async function toggle(id: string) {
  if (expanded.value === id) return reset()
  const list = projects.value
  await inspect(id, tab.value === 'dev' ? 'inspectProject' : 'inspectJob')
  const result = detail.value
  if (!list || projects.value !== list || expanded.value !== id || result?.kind !== 'project') return
  // The full inspection may discover a nested repository, recent write or
  // shared file. Remove it from the goal estimate until the next inventory.
  projects.value = { ...list, rows: list.rows.map(row => {
    if (row.id !== id) return row
    const folders = row.folders.map(folder => {
      if (folder.reason) return folder
      const item = result.rows.find(entry => entry.name === folder.name)
      if (item) return { ...folder, amount: item.amount }
      const held = result.protected.find(entry => entry.path.endsWith('/' + folder.name))
      return { ...folder, reason: held?.reason || '本次核对未通过' }
    })
    return { ...row, folders, amount: folders.reduce((sum, folder) => sum + (folder.amount || 0), 0) }
  }) }
}
watch(scanning, reset)
watch(tab, () => { focus.value = ''; clearSelection() })
watch(focus, reset)
watch(tab, value => { if (value === 'jobs') void refresh() }, { immediate: true })
useProjectInventory(() => tab.value === 'dev', true)
</script>

<template>
  <section class="projects-view review-view">
    <div class="section-heading project-toolbar">
      <div class="tab-group" role="group" aria-label="项目类型">
        <button v-for="[key, name] in tabs" :key="key" :disabled="pending || moving" :aria-pressed="tab === key"
          @click="tab = key">{{ name }}</button>
      </div>
      <div v-if="tab !== 'tasks'" class="project-tools">
        <button v-if="tab === 'dev'" class="link-button" :disabled="addingDisabled" @click="chooseLocation()"
          title="选择漏掉的项目，也可以选包含多个项目的文件夹">
          <FolderPlus :size="16"/>添加项目
        </button>
        <button class="finder" title="刷新项目列表" aria-label="刷新项目列表" :disabled="disabled" @click="refresh">
          <RefreshCw :size="15"/>
        </button>
      </div>
    </div>

    <div v-if="focus" class="session-filter">
      <span>正在查看最近变化的位置</span>
      <button class="link-button" :disabled="disabled" @click="focus = ''">显示全部</button>
    </div>
    <TaskTimeline v-if="tab === 'tasks'" managed :focus="focus" @frames="emit('frames')" @reviewed="emit('reviewed', $event)"/>
    <template v-else-if="tab === 'dev'">
      <div class="project-intro">
        <h2>本机项目
          <span v-if="findingProjects" class="truncate" role="status">
            {{ projects ? '正在更新项目列表' : '正在查找项目' }}…<template v-if="projectDirectories"> 已检查 {{ projectDirectories.toLocaleString() }} 个目录</template>
          </span>
          <span v-else-if="projects">{{ matches.length }}<template v-if="matches.length !== projects.rows.length"> / {{ projects.rows.length }}</template> 个项目</span>
        </h2>
        <p>自动查找文稿、桌面和常用代码目录。项目休眠只移走选中的依赖或构建目录。</p>
      </div>
      <details v-if="projects?.locations.length" class="project-locations">
        <summary>已记住的位置（{{ projects.locations.length }}）</summary>
        <div v-for="location in projects.locations" :key="location.id">
          <span class="truncate" :title="location.path">{{ location.path }}</span>
          <small v-if="!location.available">位置已变动或暂不可读，请重新选择</small>
          <button class="link-button" :disabled="disabled" title="仅取消记住，保留项目文件"
            @click="chooseLocation(location.id)">移除位置</button>
        </div>
      </details>
      <div v-if="feedback" class="session-filter" :role="projectError ? 'alert' : 'status'">
        <span>{{ feedback }}</span>
        <button v-if="selected.length" class="link-button" :disabled="disabled" @click="clearSelection">显示全部</button>
      </div>
      <SearchField v-if="!focus && !selected.length && projects && (query || projects.rows.length > 4)" v-model="query" class="app-filter"
        label="筛选项目" placeholder="项目、目录或开发工具"/>
      <p v-if="!findingProjects && projects && !matches.length" class="project-empty">
        {{ focus || query || selected.length ? '没有符合条件的项目' : '暂未发现项目。可以添加一个项目或包含多个项目的文件夹。' }}
      </p>
      <article v-for="row in matches" :key="row.id" class="project-entry">
        <div class="project-summary">
          <span class="volume-icon"><FolderCode :size="19"/></span>
          <div class="project-identity">
            <h3 class="truncate" :title="row.name">{{ row.name }}</h3>
            <small class="truncate" :title="row.path">{{ row.path }}</small>
          </div>
          <b>{{ !row.folders.length ? '仅查看' : row.folders.some(f => f.amount == null) ? '统计不全' : size(row.amount) }}</b>
          <button class="finder" :aria-label="'在 Finder 中查看 ' + row.name" @click="show(row.id)"><FolderSearch :size="16"/></button>
        </div>
        <div v-if="row.folders.length" class="project-details">
          <div v-for="f in row.folders" :key="f.tool" class="tool-row">
            <span>{{ purpose(f.tool) }} · {{ f.name }} <b v-if="row.folders.length > 1">{{ size(f.amount) }}</b></span>
            <small>{{ restoreHint(f) }}</small>
            <details v-if="f.command">
              <summary>{{ f.asleep ? '恢复项目' : '如何恢复' }}</summary>
              <p>参考 {{ f.lock }}。请确认信任这个项目，再在项目根目录手动执行。安装或构建可能运行项目脚本。</p>
              <code class="selectable">{{ f.command }}</code>
            </details>
          </div>
          <div class="project-actions">
            <button class="link-button" :aria-pressed="row.pinned" :aria-label="(row.pinned ? '取消保留 ' : '保留项目 ') + row.name"
              :disabled="disabled" @click="pin(row)">
              <component :is="row.pinned ? BookmarkCheck : Bookmark" :size="14"/>{{ row.pinned ? '已保留' : '保留' }}
            </button>
            <button v-if="reviewable(row) || expanded === row.id" class="inspect-button" :disabled="disabled" :aria-expanded="expanded === row.id"
              @click="toggle(row.id)">{{ expanded === row.id ? '收起' : '核对休眠' }}<ChevronRight :size="13"/></button>
            <small v-else class="project-status">{{ row.folders.every(f => f.asleep) ? '已休眠' : row.pinned ? '' : '仅查看' }}</small>
          </div>
        </div>
        <template v-if="expanded === row.id">
          <p v-if="inspecting" class="context-note" role="status">正在核对目录、交付物和共享文件…</p>
          <Checklist v-if="detail" :key="detail.token" :items="detail.rows" :inspection="detail" @reviewed="emit('reviewed', $event)">
            <p class="context-note">请停止构建，确认目录中没有需要保留的修改。恢复时可能需要联网。</p>
          </Checklist>
        </template>
      </article>
      <p class="project-scope">按依赖和构建文件的占用排序。整盘扫描后会补充其他位置的项目。
        <span v-if="matches.some(row => !row.folders.length)">标注「仅查看」的项目没有可核对的生成目录。</span>
        <span v-if="projects?.limited">本次查找已达上限，可单独添加未列出的项目。</span>
        <span v-if="projects?.skipped">有 {{ projects.skipped }} 个位置无法读取或已变化。</span>
      </p>
      <div class="project-extra">
        <div class="section-heading">
          <h3>Docker Desktop</h3>
          <button class="link-button" :disabled="disabled" @click="docker">查看本机 Docker 占用</button>
        </div>
        <p>按需读取本机用量。镜像和卷可能由多个项目共用，需在 Docker 中管理。</p>
        <div v-for="row in dock" :key="row.name" class="docker-row">
          <b>{{ row.name }}</b><span>{{ row.size }}</span><span>Docker 估计可回收 {{ row.reclaim }}</span>
        </div>
      </div>
    </template>

    <template v-else>
      <div class="project-intro">
        <h2>已登记的任务<span v-if="jobs">{{ jobs.rows.length }} 项</span></h2>
        <p>只核对 Agent 在独立工作区登记的临时文件。未登记文件和 outputs 交付物始终保留。</p>
      </div>
      <details v-if="jobs" class="project-extra">
        <summary>连接本机 Agent（MCP）</summary>
        <p>在支持 MCP 的客户端添加下方 stdio 配置。客户端可创建工作区、登记文件和结束任务，没有清理权限。未改动你的客户端设置。</p>
        <pre class="selectable">{{ JSON.stringify({ mcpServers: { agentdisk: jobs.server } }, null, 2) }}</pre>
        <p>让 Agent 先调用 begin_task，将中间文件写入 work、交付物写入 outputs，再调用 register_artifacts 和 finish_task。结束后刷新此页。</p>
      </details>
      <p v-if="asking" class="context-note" role="status">读取本机登记…</p>
      <p v-else-if="!jobs?.rows.length" class="project-empty">暂时没有登记。使用已有的 Codex 记录可切换到「Codex 任务」。</p>
      <article v-for="row in jobs?.rows" :key="row.id" class="project-entry">
        <div class="project-summary">
          <span class="volume-icon"><Workflow :size="19"/></span>
          <div class="project-identity">
            <h3 class="truncate" :title="row.name">{{ row.name }}</h3>
            <small>{{ when(row.done || row.created) }} · {{ row.done ? '已结束' : '进行中' }} · 已登记 {{ row.files }} 个文件</small>
          </div>
          <b>{{ size(row.amount) }}</b>
          <button class="finder" :aria-label="'在 Finder 中查看 ' + row.name" @click="show(row.id)"><FolderSearch :size="16"/></button>
        </div>
        <div class="project-details">
          <small>{{ row.kept ? '另有交付物 ' + size(row.kept) : '没有已登记的交付物，全部保留' }}</small>
          <button v-if="row.done && row.amount && row.kept" class="inspect-button" :disabled="disabled"
            :aria-expanded="expanded === row.id" @click="toggle(row.id)">
            {{ expanded === row.id ? '收起' : '核对临时文件' }}<ChevronRight :size="13"/>
          </button>
        </div>
        <template v-if="expanded === row.id">
          <p v-if="detail?.blocked" class="context-note">{{ detail.blocked }}</p>
          <Checklist v-if="detail" :key="detail.token" :items="detail.rows" :inspection="detail" @reviewed="emit('reviewed', $event)">
            <p class="context-note">登记的用途来自 Agent，仍需自行核对。一次最多选择 50 项。</p>
          </Checklist>
        </template>
      </article>
    </template>
  </section>
</template>

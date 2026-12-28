import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { trackMove } from './goals'
import type { Analysis, Changes, DiskReport, DiskTopic, Eligible, Inspection, MoveOutcome, Projects, QuickOffers, Report, Summary, Volume } from './model'

type Sender = { postMessage: (body: string) => void }
type Host = Window & { webkit?: { messageHandlers?: { agentDiskData?: Sender } } }
type Progress = {
  files: number, label: string, bytes: number, phase?: 'scan' | 'index',
  skipped?: number, speed?: number, elapsed?: number, categories?: DiskReport['categories'],
}
type Cleaning = { done: number, count: number }
type Reply = {
  request: number, comparing?: { done: number, total: number }, progress?: Progress,
  cleaning?: Cleaning, pictures?: Cleaning, result?: unknown, error?: string, cancelled?: boolean,
  diskProgress?: Progress, diskMoving?: Cleaning, changes?: Changes,
}
type DiskScan = { disk: DiskReport, volume: Volume }
type Scan = { volume: Volume, report: Report, eligible: Eligible }
type Params = Record<string, unknown>
const channel = (window as Host).webkit?.messageHandlers?.agentDiskData
const secret = document.getElementById('agentdisk-app')?.dataset.channel
export const connected = !!channel && !!secret
const waiting = new Map<number, (data: Reply) => void>()
let scanRevision = 0
let serial = 0
export const preparing = ref(connected)
export const progress = ref<Progress>()
export const diskProgress = ref<Progress>()
export const diskQueued = computed(() => !!progress.value && !!diskProgress.value)
export const diskMoving = ref<Cleaning>()
export const diskReport = shallowRef<DiskReport>()
const diskSnapshot = computed(() => diskReport.value?.snapshot)
export const volume = ref<Volume>(null)
export const last = shallowRef<Summary>()
export const report = shallowRef<Report>()
export const eligible = ref<Eligible>({ count: 0, amount: 0 })
export const moving = ref(false)
export const comparing = ref<Reply['comparing']>()
export const cleaning = ref<Cleaning>()
export const pictureProgress = ref<Cleaning>()
export const viewingPicture = ref(false)
export const quick = shallowRef<QuickOffers>()
export const analysis = shallowRef<Analysis>({ status: 'local' })
export const analyzing = computed(() => analysis.value.status === 'pending')
let analysisRevision = 0
export const scanning = computed(() => !!progress.value || !!diskProgress.value)
export const notice = ref('')
export const snapshot = computed(() => report.value?.snapshot)
export const changes = shallowRef<Changes>()
export const projects = shallowRef<Projects>()
const projectSource = computed(() => ({ snapshot: snapshot.value, disk: diskSnapshot.value }))
const projectRequest = shallowRef<typeof projectSource.value>()
export const projectDirectories = ref(0)
export const findingProjects = computed(() => !!projectRequest.value)
watch(projectSource, () => { projects.value = undefined }, { flush: 'sync' })

window.addEventListener('agentdisk:data', event => {
  const data = (event as CustomEvent<Reply>).detail
  if (data.changes) {
    changes.value = data.changes
    if (!data.request) return
  }
  if (data.diskProgress) {
    if (diskProgress.value) diskProgress.value = data.diskProgress
    return
  }
  if (data.diskMoving) {
    if (moving.value) diskMoving.value = data.diskMoving
    return
  }
  if (data.comparing) {
    if (comparing.value) comparing.value = data.comparing
    return
  }
  if (data.pictures) {
    if (moving.value) pictureProgress.value = data.pictures
    return
  }
  if (data.cleaning) {
    if (cleaning.value) cleaning.value = data.cleaning
    return
  }
  if (data.progress) {
    if (progress.value) progress.value = data.progress
    return
  }
  waiting.get(data.request)?.(data)
  waiting.delete(data.request)
})

export function call<T>(op: string, args: Params = {}): Promise<T | undefined> {
  if (!connected) return Promise.resolve(undefined)
  const request = ++serial
  const source = op === 'projects' ? projectSource.value : undefined
  return new Promise(resolve => {
    waiting.set(request, reply => {
      if (reply.error && (!source || source === projectSource.value) && (!args.snapshot || args.snapshot === snapshot.value ||
          args.snapshot === diskSnapshot.value)) notice.value = reply.error
      resolve(reply.result as T | undefined)
    })
    channel!.postMessage(JSON.stringify({ request, secret, op, args }))
  })
}

export async function monitor(enabled: boolean) {
  const state = await call<Changes>('setMonitoring', { enabled })
  if (state && !changes.value?.unavailable) changes.value = state
}

// A goal may reuse its inventory. Opening the project list always checks for
// changes. Join a matching request, or wait for an older scan to finish.
export function useProjectInventory(active: () => boolean, recheck = false) {
  let checked: typeof projectSource.value | undefined
  watch([active, projectSource, projectRequest, progress, moving], ([open, source, request, scan, busy]) => {
    if (!open) { checked = undefined; return }
    if (!source.snapshot || checked === source || scan || busy || (request && request !== source)) return
    checked = source
    if (!request && (recheck || !projects.value)) void findProjects()
  }, { immediate: true })
}

export async function findProjects(action: 'projects' | 'chooseProject' | 'forgetProjectLocation' = 'projects', location?: string) {
  const source = projectSource.value
  const id = source.snapshot
  if (!id || findingProjects.value || moving.value) return
  projectRequest.value = source
  if (action !== 'projects') notice.value = ''
  try {
    type Batch = Projects | { cursor: string, checked: number }
    let data = await call<Batch>(action, action === 'chooseProject' ? {}
      : action === 'forgetProjectLocation' ? { snapshot: id, id: location } : { snapshot: id, cursor: '' })
    while (source === projectSource.value && data && 'cursor' in data) {
      projectDirectories.value = data.checked
      data = await call<Batch>('projects', { snapshot: id, cursor: data.cursor })
    }
    if (source === projectSource.value && data && 'rows' in data) {
      projects.value = data
      return data
    }
  } finally {
    projectDirectories.value = 0
    projectRequest.value = undefined
  }
}

export function cancelComparison() {
  if (comparing.value) return call('cancel')
}

export function stopAnalysis() {
  if (!analyzing.value) return
  analysisRevision++
  analysis.value = { status: 'stopped' }
  void call('agentCancel')
}

// The result belongs to the current scan, not the lifetime of a menu.
export async function analyze(prompt = false) {
  if (!snapshot.value || scanning.value || moving.value || analyzing.value) return
  const insights = eligible.value.insights
  const agentFiles = eligible.value.count - (quick.value?.shared?.count ?? 0)
  if (!agentFiles && !eligible.value.taskCount && !insights?.media.count &&
      !insights?.pictures.frames.count && !insights?.pictures.generated.count &&
      !insights?.sessions.claude.inactiveCount && !insights?.sessions.codex.inactiveCount && !insights?.sessions.codex.archivedCount) {
    analysis.value = { status: 'local' }
    return
  }
  const ticket = ++analysisRevision
  const id = snapshot.value
  analysis.value = { status: 'pending' }
  const result = await call<Analysis>('agentAnalyze', { snapshot: id, prompt })
  if (ticket === analysisRevision && snapshot.value === id) {
    analysis.value = result ?? { status: 'error' }
  }
}

export function updateEligible(next: Eligible) {
  if (JSON.stringify(next) !== JSON.stringify(eligible.value)) {
    stopAnalysis()
    analysis.value = { status: 'local' }
  }
  eligible.value = next
  quick.value = next.quick
}

export async function finishMove(token: string, reviewed: (result: MoveOutcome) => void) {
  moving.value = true
  const confirmed = await call<MoveOutcome | false>('confirm', { snapshot: snapshot.value, token })
  pictureProgress.value = undefined
  moving.value = false
  if (confirmed === false) {
    notice.value = '已取消，未移动任何文件'
    return
  }
  if (confirmed) await refreshAfterMove(confirmed, reviewed)
}

export async function cleanSafe(ticket: string, grant: string, reviewed: (result: MoveOutcome) => void) {
  if (!connected || moving.value || !ticket) return
  const offer = Object.values(quick.value ?? {}).find(row => row.token === ticket)
  if (!offer) return
  moving.value = true
  notice.value = ''
  cleaning.value = { done: 0, count: offer.count }
  stopAnalysis()
  // The native handler interrupts a long startup scan. Ignore late responses
  // and never let them trigger model analysis or replace the cleanup result.
  scanRevision++
  progress.value = undefined
  const result = await call<MoveOutcome>('cleanSafe', { ticket, grant })
  cleaning.value = undefined
  moving.value = false
  if (result) await refreshAfterMove(result, reviewed)
  else {
    const warning = notice.value || '未能确认操作结果，请查看操作记录。'
    quick.value = undefined
    await scan('scan', false)
    notice.value = warning
  }
}

async function refreshAfterMove(confirmed: MoveOutcome, reviewed: (result: MoveOutcome) => void) {
  trackMove(confirmed)
  stopAnalysis()
  diskReport.value = undefined
  quick.value = undefined
  report.value = last.value = undefined
  eligible.value = { count: 0, amount: 0 }
  reviewed(confirmed)
  await scan('scan', false)
}

export async function scanDisk() {
  if (!connected || preparing.value || diskProgress.value || moving.value || comparing.value) return
  notice.value = ''
  diskProgress.value = { files: 0, bytes: 0, label: '正在准备' }
  // One click during startup is enough. The native host permits one traversal at a time.
  if (!progress.value) await runDiskScan()
}

async function runDiskScan() {
  const data = await call<DiskScan>('scanDisk')
  if (data) {
    diskReport.value = data.disk
    volume.value = data.volume
  } else if (!notice.value) {
    notice.value = diskReport.value ? '已取消整盘扫描，仍显示上次完成的结果' : '已取消整盘扫描'
  }
  diskProgress.value = undefined
}

export async function releaseDisk() {
  const id = diskSnapshot.value
  if (!id || scanning.value || moving.value) return
  const result = await call<{volume: Volume}>('releaseDisk', { snapshot: id })
  if (result && id === diskSnapshot.value) {
    diskReport.value = undefined
    volume.value = result.volume
    notice.value = '本次整盘报告已关闭，临时索引已释放。'
  }
}

export async function moveDisk(ids: string[], group?: string, topic?: DiskTopic) {
  const id = diskSnapshot.value
  if (!id || scanning.value || moving.value || comparing.value) return
  notice.value = ''
  moving.value = true
  try {
    const plan = await call<{ token: string }>('previewDisk', { snapshot: id, ids, group, topic })
    if (!plan) return
    const value = await call<(DiskScan & { outcome: MoveOutcome }) | false>('confirmDisk',
      { snapshot: id, token: plan.token })
    if (value === false) {
      notice.value = '已取消，未移动任何文件'
      return
    }
    if (value) {
      diskReport.value = value.disk
      volume.value = value.volume
      trackMove(value.outcome)
      return value.outcome
    }
    diskReport.value = undefined
    notice.value ||= '未能确认操作结果，请查看操作记录后重新扫描。'
  } finally {
    diskMoving.value = undefined
    moving.value = false
  }
}

export async function scan(op: 'scan' | 'choose' | 'forget' = 'scan', autoAnalyze = true) {
  if (!connected || moving.value || comparing.value) return
  if (scanning.value) {
    if (op === 'scan') {
      if (diskQueued.value) diskProgress.value = undefined
      await call('cancel')
    }
    return
  }
  stopAnalysis()
  const revision = ++scanRevision
  progress.value = { files: 0, bytes: 0, label: '正在准备' }
  notice.value = ''
  const data = await call<Scan>(op)
  if (revision !== scanRevision) return
  if (data) {
    report.value = last.value = data.report
    updateEligible(data.eligible)
    volume.value = data.volume
  } else if (!notice.value && op !== 'choose' && !diskQueued.value) {
    notice.value = report.value ? '已取消扫描，仍显示上次完成的结果' : '已取消扫描'
  }
  progress.value = undefined
  if (diskProgress.value) return runDiskScan()
  if (data && autoAnalyze && op === 'scan') void analyze()
}

export async function start() {
  const data = await call<{ volume: Volume, last: Summary | null, quick: QuickOffers | null }>('boot')
  preparing.value = false
  if (data && !report.value) {
    quick.value = data.quick ?? undefined
    last.value = data.last ?? undefined
    volume.value = data.volume
    if (!scanning.value) await scan()
  }
}

export async function refreshVolume() {
  if (scanning.value || moving.value || comparing.value || document.hidden) return
  const reading = await call<Volume>('volume')
  if (reading !== undefined) volume.value = reading
}

export function reveal(id: string) {
  if (id) void call('reveal', { id, snapshot: snapshot.value })
}

type Folder = { id: string, name: string, files: number, amount: number, logical: number }
export type Results<T> = {
  rows: T[], more: boolean, count?: number, amount?: number, offset?: number, crumbs?: Folder[],
  autoPreview?: boolean, location?: string,
  recent?: number, recentCount?: number, reviewable?: number, held?: number, blocked?: number, suggestedCount?: number, suggestedAmount?: number,
}

export function useInspection() {
  const detail = shallowRef<Inspection>()
  const inspecting = ref(false)
  const expanded = ref('')
  let revision = 0
  const release = (review: Inspection | undefined, id: string | undefined) => {
    if (review?.kind === 'task' && id && snapshot.value === id) {
      void call('releaseTasks', { snapshot: id, inspections: [review.token] })
    }
  }
  const original = snapshot.value
  function reset() {
    revision++
    release(detail.value, original)
    detail.value = undefined
    inspecting.value = false
    expanded.value = ''
  }
  async function inspect(id: string, op: 'inspectApp' | 'inspectProject' | 'inspectJob' | 'inspectTask' = 'inspectApp') {
    if (scanning.value || moving.value) return
    reset()
    const ticket = revision
    expanded.value = id
    inspecting.value = true
    const args = { snapshot: snapshot.value, id }
    const data = await call<Inspection>(op, args)
    if (ticket !== revision) return release(data, args.snapshot)
    inspecting.value = false
    detail.value = data
    if (!data) reset()
  }
  onScopeDispose(reset)
  return { detail, inspecting, expanded, inspect, reset }
}

// Drop stale replies after a sort, a new scan, or an unmount. Only the visible
// page is retained even if the index contains hundreds of thousands of files.
export function usePage<T>(op: string, filters: () => Params | undefined) {
  const data = shallowRef<Results<T>>({ rows: [], more: false })
  const offset = ref(0)
  const busy = ref(false)
  const params = computed(filters)
  const revision = op === 'diskItems' || op === 'diskGroups' ? diskSnapshot : snapshot
  let current = 0
  async function load(start?: number) {
    const ticket = ++current
    const filter = params.value
    const id = revision.value
    const history = op === 'history'
    if (!filter || (!id && !history)) {
      busy.value = false
      data.value = { rows: [], more: false }
      return
    }
    busy.value = true
    const args: Params = { ...filter, ...(history ? {} : { snapshot: id }), offset: start ?? 0 }
    if (start != null) delete args.anchor
    const value = await call<Results<T>>(op, args)
    if (ticket !== current) return
    busy.value = false
    if (!value) {
      data.value = { rows: [], more: false }
      return
    }
    offset.value = value.offset ?? start ?? 0
    data.value = value
  }
  watch([params, revision], () => { void load() }, { immediate: true })
  onScopeDispose(() => current++)
  return { data, offset, busy, load }
}

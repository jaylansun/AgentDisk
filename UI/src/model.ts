export const sources = {
  codex: { label: 'Codex', color: 'blue' },
  claude: { label: 'Claude Code', color: 'orange' },
  shared: { label: '共享与未归属', color: 'purple' },
} as const
export type Source = keyof typeof sources
export const sourceKeys = Object.keys(sources) as Source[]
export type Scope = Source | 'all' | 'saved'
export type Page = 'plan' | 'projects' | 'disk' | 'apps' | 'sessions' | 'history'
export type DiskView = 'folders' | 'largest' | 'trends' | 'volume'
export type DiskCategory = 'downloads' | 'desktop' | 'documents' | 'personal' | 'media' | 'apps' |
  'library' | 'agent' | 'cache' | 'developer' | 'logs' | 'users' | 'system' | 'trash'
export type DiskTopic = 'installers' | 'archives' | 'videos' | 'cache' | 'build' | 'logs' | 'personal'
export type DiskEntry = {
  id: string, name: string, path: string, folder: boolean, amount: number, logical: number,
  files: number, modified: number, category: DiskCategory, partial: boolean, topic: DiskTopic | '',
  reason: string, group?: string,
}
export type DiskReport = {
  snapshot: string, when: number, seconds: number, files: number, amount: number, complete: boolean,
  categories: (Amount & { id: DiskCategory, selectable?: number })[],
  topics: (Amount & { id: DiskTopic })[], skips: Record<string, number>,
  transferred: number, transferCount: number, batchLimit: number, indexBytes: number,
}
export type Volume = { free: number, total: number } | null
export type Growth = {
  kind: 'task' | 'root' | 'volume' | 'app' | 'project' | 'build' | 'personal', key: string, name: string,
  amount: number, delta: number, since: number, when: number, spike: boolean, live: boolean,
}
export type Changes = {
  enabled: boolean, unavailable?: boolean, watched: number, baselines: number, complete: boolean, rows: Growth[],
}
export type Project = {
  id: string, name: string, path: string, pinned: boolean, amount: number,
  folders: { name: string, tool: string, amount: number | null, manifest: string, lock: string,
    command: string, asleep: boolean, reason: string }[],
}
export type Projects = {
  rows: Project[], limited: boolean, skipped: number, matches: string[],
  locations: { id: string, path: string, available: boolean }[],
}
export type Job = { id: string, name: string, created: number, done: number | null, files: number, amount: number, kept: number }
export type Jobs = { rows: Job[], server: { command: string, args: string[] } }
export type AppSizes = {
  rows: { id: string, body: number | null, related: number | null, complete: boolean, parts: { label: string, amount: number }[] }[],
  cursor: string, scanned: number, total: number,
  leftovers: { id: string, identifier: string, label: string, amount: number | null, last: number }[], limited: boolean,
}
export type CleanupSource = 'all' | Source
export type RiskLevel = 'safe' | 'caution' | 'danger' | 'protected'
export type Risk = RiskLevel | 'mixed'
export type Amount = { count: number, amount: number }
export type QuickOffers = Partial<Record<CleanupSource, Amount & { token: string }>>
export type Retained = Amount & { name: string, id: string, key: string, source: Source, path: string }
export type Purpose = Amount & { source: Source, family: string, old: number }
export type Subset = '' | 'archived' | 'inactive' | 'dormant'
export type PictureKind = 'frames' | 'generated'
export type PictureSample = { src?: string, reason?: string }
export type PictureUsage = Amount & { groups: number, reviewable: number }
export type PictureSummary = Record<PictureKind, PictureUsage> & { limited: boolean }
export type PictureGroup = Amount & {
  id: string, name: string, folder: string, reveal: string, task: string, kept: number, modified: number,
  recent: boolean, samples: number[], reason: string, output: string,
}
export type PictureSelection = Amount & { ids: string[], page: string }
export const defaultSessionOrder = 'size'
export type SessionUsage = Amount & {
  inactive: number, inactiveCount: number, dormant: number, dormantCount: number,
  archived: number, archivedCount: number, largest: number, saved: number,
}
export type MediaSummary = Amount & { groups: number, limited: boolean, logical: number, copies: number, working: number }
export type ComparedFile = { id: string, path: string, note: string, role: string, target: string, amount: number }
export type MatchGroup = { index: number, name: string, size: number, count: number, selectable: number }
export type Comparison = Amount & {
  token: string, copies: number, inspected: number, skipped: number, selectable: number, more: boolean,
  rows: MatchGroup[],
}
export type Insights = {
  pictures: PictureSummary,
  breakdown: Purpose[], sessions: Record<'codex' | 'claude', SessionUsage>, media: MediaSummary, pairs: MediaSummary,
  tasks: Amount & {
    outputs: number, delivered: number, deliveredAmount: number, withoutFrames: number,
    temporary: number, originals: number, recent: number, recentCount: number, held: number, pinned: number, pinnedAmount: number,
  },
}
export type Eligible = Amount & {
  insights?: Insights,
  tasks?: number, taskCount?: number, quick?: QuickOffers, retained?: Retained[],
  levels?: Record<CleanupSource, Record<RiskLevel, Amount>>,
}
export type Analysis = {
  status: 'local' | 'available' | 'pending' | 'stopped' | 'done' | 'error', provider?: 'codex' | 'claude',
  focus?: 'files' | 'tasks' | 'media' | 'sessions' | PictureKind, reason?: string, error?: string,
}
export type Sample = { when: number, sizes: Record<Source, number> }
export type Summary = Sample & {
  counts: Record<Source, number>
  logical: number
  files: number
  seconds: number
  skips: Record<string, number>
  complete: boolean
}
export type Report = Summary & {
  snapshot: string, roots: Entry[], samples: Sample[], attributed: Record<Source, number>,
}
export type Slice = { id: string, label: string, color: string, amount: number, tone?: string }
export type Entry = {
  id: string, source: Source, path: string, name: string, amount: number,
  logical: number, modified: number, files: number, folder?: boolean, kind?: string,
  key?: string, state?: string, custom?: boolean, duplicate?: boolean, risk?: Risk,
}
export type SessionBrief = {
  title?: string, start?: string, latest?: string, reply?: string, partial?: boolean, reason?: string,
  created?: number, firstAt?: number, lastAt?: number,
}
export type Session = {
  id: string, name: string, source: Source, uuid: string, project: string, logical: number,
  modified: number, files: number, amount: number, saved: boolean, alias: string, archived?: number,
  related?: (Amount & { id: string, family: string })[],
  indexedTitle?: string, titleKind?: string, nickname?: string, parentTitle?: string,
  created?: number, activity?: number, updated?: number,
  brief?: SessionBrief, protection?: string, readable?: boolean, subrecords?: number,
}
export type Candidate = {
  id: string, name: string, amount: number, modified: number,
  path: string, source?: Source, impact: string, risk?: RiskLevel, rebuildable?: boolean,
  kind?: 'duplicate' | 'work' | 'app' | 'data' | 'profile' | 'codexData' | 'dependency' | 'registered',
  files?: number, examples?: string[],
}
type InspectionKind = 'session' | 'duplicates' | 'uninstall' | 'codexUninstall' | 'codexRetry' | 'task' | 'project' | 'manifest' | PictureKind
export type Inspection = {
  token: string, kind: InspectionKind, name: string, rows: Candidate[],
  blocked?: string, protected: { path: string, reason: string, name?: string, amount?: number, revealable?: boolean }[],
}
export type WorkSelection = { inspection: string, rows: Candidate[] }
export type Application = {
  id: string, name: string, identifier: string, release: string, path: string, duplicate: boolean, codex?: boolean, retry?: boolean, icon?: string,
  body?: number | null,
}
export type OldTask = {
  id: string, name: string, date: string, files: number, amount: number, modified: number, kept: number,
  held: number, blocked: number, pinned: boolean, recent: boolean, composition: Record<string, number>,
  roles: Partial<Record<'work' | 'tmp', 'original' | 'media' | 'unknown'>>, temporary: number, frames: number,
}
export type Receipt = {
  original: string, destination: string, amount: number, reason: string,
  status: 'moved' | 'skipped' | 'failed' | 'pending',
}
export type MoveOutcome = Record<Receipt['status'], number> & { amount: number, freeDelta?: number | null }
export type Activity = ({ type: 'scan' } & Summary) | {
  type: 'move', kind: 'files' | InspectionKind | 'cleanup' | 'safe' | 'disk', when: number, before: number | null, after: number | null,
  op: number, outcome: MoveOutcome, items: Receipt[], more: boolean,
}

export function size(bytes?: number | null): string {
  if (bytes == null || !Number.isFinite(bytes)) return '—'
  const rank = Math.min(5, Math.max(0, Math.floor(Math.log2(Math.abs(bytes) || 1) / 10)))
  const value = bytes / 1024 ** rank
  return Number(value.toFixed(Math.abs(value) >= 10 ? 1 : 2)) + ' ' + ['B','KiB','MiB','GiB','TiB','PiB'][rank]
}
export function change(bytes: number) {
  return (bytes > 0 ? '+' : '') + size(bytes)
}
const two = (n: number) => String(n).padStart(2, '0')
export function when(unix: number, precise = false) {
  const d = new Date(unix * 1000)
  if (!unix || isNaN(d.getTime())) return '—'
  return (precise ? d.getFullYear() + '/' : '') + two(d.getMonth() + 1) + '/' + two(d.getDate()) +
    ' ' + two(d.getHours()) + ':' + two(d.getMinutes()) + (precise ? ':' + two(d.getSeconds()) : '')
}
export function sessionTime(s: Session, byCreation = false) {
  const created = byCreation && !!s.created
  const value = (created ? s.created : s.activity) || s.modified
  const label = created ? '创建' : s.activity ? '活动' : '文件修改'
  const full = when(value, true)
  const compact = new Date(value * 1000).getFullYear() === new Date().getFullYear() ? when(value) : full.slice(0, -3)
  return { label, full, compact, iso: value > 0 && full !== '—' ? new Date(value * 1000).toISOString() : undefined }
}
export const total = (counts: Record<string, number>) => Object.values(counts).reduce((a, b) => a + b, 0)
export function distribution(volume: Volume, data?: Summary): Slice[] {
  if (!volume) return []
  const used = volume.total - volume.free
  // Clones can share blocks. Never stretch the chart beyond the measured volume.
  const split = data && total(data.sizes) <= used ? sourceKeys.map(id => ({
    id, label: id === 'shared' ? '其他已扫描' : sources[id].label, color: sources[id].color, amount: data.sizes[id],
  })) : []
  return [...split, { id: 'other', label: split.length ? '其余已用' : '卷已用', color: 'mint',
    amount: used - split.reduce((sum, s) => sum + s.amount, 0) },
    { id: 'free', label: '可用空间', color: 'neutral', amount: volume.free }]
}

export const sources = {
  codex: { label: 'Codex', color: 'blue' },
  claude: { label: 'Claude Code', color: 'orange' },
  shared: { label: '共享与未归属', color: 'purple' },
} as const
export type Source = keyof typeof sources
export const sourceKeys = Object.keys(sources) as Source[]
export type Scope = Source | 'all' | 'saved'
export type Page = 'plan' | 'disk' | 'apps' | 'sessions' | 'history'
export type DiskView = 'folders' | 'largest' | 'trends'
export type Volume = { free: number, total: number } | null
export type CleanupSource = 'all' | 'codex' | 'claude'
export type RiskLevel = 'safe' | 'caution' | 'danger' | 'protected'
export type Risk = RiskLevel | 'mixed'
export type Amount = { count: number, amount: number }
export type QuickOffers = Partial<Record<CleanupSource, Amount & { token: string }>>
export type Retained = Amount & { name: string, id: string, key: string, source: Source, path: string }
export type Eligible = Amount & {
  tasks?: number, taskCount?: number, quick?: QuickOffers, retained?: Retained[],
  levels?: Record<CleanupSource, Record<RiskLevel, Amount>>,
}
export type Analysis = {
  status: 'local' | 'available' | 'pending' | 'stopped' | 'done' | 'error', provider?: 'codex' | 'claude',
  focus?: 'files' | 'tasks', reason?: string, error?: string,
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
export type Slice = { id: string, label: string, color: string, amount: number }
export type Entry = {
  id: string, source: Source, path: string, name: string, amount: number,
  logical: number, modified: number, files: number, folder?: boolean, kind?: string,
  key?: string, state?: string, custom?: boolean, duplicate?: boolean, risk?: Risk,
}
export type Session = {
  id: string, name: string, source: Source, uuid: string, project: string, logical: number,
  modified: number, files: number, amount: number, saved: boolean, alias: string,
}
export type Candidate = {
  id: string, name: string, amount: number, modified: number,
  path: string, source?: Source, impact: string, risk?: RiskLevel, rebuildable?: boolean, kind?: 'work' | 'app' | 'data' | 'profile' | 'codexData',
  files?: number, examples?: string[],
}
type InspectionKind = 'uninstall' | 'codexUninstall' | 'codexRetry' | 'task'
export type Inspection = {
  token: string, kind: InspectionKind, name: string, rows: Candidate[],
  blocked?: string, protected: { path: string, reason: string, name?: string, amount?: number, revealable?: boolean }[],
}
export type WorkSelection = { inspection: string, rows: Candidate[] }
export type Application = {
  id: string, name: string, identifier: string, release: string, path: string, duplicate: boolean, codex?: boolean, retry?: boolean, icon?: string,
}
export type OldTask = {
  id: string, name: string, date: string, files: number, amount: number, modified: number, kept: number,
  held: number, blocked: number,
}
export type Receipt = {
  original: string, destination: string, amount: number, reason: string,
  status: 'moved' | 'skipped' | 'failed' | 'pending',
}
export type MoveOutcome = Record<Receipt['status'], number> & { amount: number }
export type Activity = ({ type: 'scan' } & Summary) | {
  type: 'move', kind: 'files' | InspectionKind | 'cleanup' | 'safe', when: number, before: number | null, after: number | null,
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

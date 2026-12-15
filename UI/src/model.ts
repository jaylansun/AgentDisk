// Synthetic, decimal MB throughout. The preview never opens an Agent directory.
export const sources = {
  codex: { label: 'Codex', color: 'blue', history: [28800, 30400, 29900, 31900, 33300, 32700, 36100] },
  claude: { label: 'Claude Code', color: 'orange', history: [15100, 15600, 16200, 15800, 16900, 17000, 17400] },
  shared: { label: '共享与未归属', color: 'purple', history: [7800, 7600, 7800, 7800, 8300, 8000, 8400] },
} as const
export type Source = keyof typeof sources
export const sourceKeys = Object.keys(sources) as Source[]
export type Scope = Source | 'all' | 'saved'
export type Page = 'overview' | 'disk' | 'sessions' | 'plan' | 'history'

export const parts = [
  { name: '工作文件', color: 'blue', note: '需要人工核对' },
  { name: '交付成果', color: 'mint', note: '始终保护' },
  { name: '会话记录', color: 'purple', note: '始终保护' },
  { name: '可审查项', color: 'orange', note: '仅供预览' },
] as const
export interface Session {
  id: string
  name: string
  source: Source
  when: string
  files: number
  sizes: [number, number, number, number]
  reason: string
  candidate?: { name: string, path: string, impact: string }
}

// Ordered by last write. Shared data is represented only once.
export const sessions: Session[] = [
  { id: 'v1', name: '视频课程剪辑', source: 'codex', when: '今天 09:42', files: 382,
    sizes: [12000, 1810, 190, 2800], reason: '工作目录由用户关联。两个项目共用的素材在共享区单独统计。',
    candidate: { name: '预览渲染缓存', path: '课程剪辑 / 缓存 / 预览帧', impact: '下次预览时需要重新渲染。' } },
  { id: 'k1', name: '知识库检索调试', source: 'claude', when: '今天 08:23', files: 590,
    sizes: [7040, 940, 440, 180], reason: '主会话和两个子会话有明确的父子标识。历史记录受保护。',
    candidate: { name: '过期轮转日志', path: '知识库 / 日志 / 上月归档', impact: '会失去上月的调试线索。' } },
  { id: 'p1', name: '商品图批量处理', source: 'codex', when: '昨天 21:05', files: 815,
    sizes: [8420, 2280, 80, 620], reason: '任务清单指向唯一的图片工作目录。原始素材与导出图片均保留。',
    candidate: { name: '缩略图缓存', path: '商品图 / 缓存 / 缩略图', impact: '再次浏览时需要生成缩略图。' } },
  { id: 's1', name: '项目共用素材', source: 'shared', when: '昨天 17:36', files: 86,
    sizes: [8400, 0, 0, 0], reason: '多个工作目录引用同一组素材。未计入任何单独的会话，仅在共享区统计一次。' },
  { id: 'w1', name: '首页布局优化', source: 'claude', when: '昨天 16:14', files: 383,
    sizes: [4260, 1080, 60, 0], reason: '已按记录标识归并分段。项目源码和导出资源保持原位。' },
  { id: 't1', name: '开发环境迁移', source: 'codex', when: '12 月 12 日', files: 982,
    sizes: [4830, 180, 190, 0], reason: '已核实会话工作目录。工作树、配置与会话历史保持原位。' },
  { id: 'd1', name: '数据管道测试', source: 'claude', when: '12 月 10 日', files: 290,
    sizes: [3500, 584, 116, 0], reason: '项目目录由用户确认。测试输出没有可重建的证据。' },
  { id: 'a1', name: '桌面工具原型', source: 'codex', when: '12 月 8 日', files: 265,
    sizes: [3030, 1020, 150, 0], reason: '会话记录中的项目标识一致。设计稿与实现文件均受保护。' },
]
export const total = (s: Session) => s.sizes.reduce((sum, n) => sum + n, 0)
export const sum = (rows: Session[]) => rows.reduce((n, s) => n + total(s), 0)
export function size(mb: number): string {
  return mb >= 1000 ? Number((mb / 1000).toFixed(3)) + ' GB' : mb + ' MB'
}

export const sourcesSummary = sourceKeys.map(key => {
  const rows = sessions.filter(s => s.source === key)
  const amount = sum(rows)
  const src = sources[key]
  return { ...src, key, rows, amount, trend: [...src.history, amount] }
})
export const agentTotal = sum(sessions)
export const capacity = 512000
export const categories = [
  { id: 'agents', label: 'Agent 数据', amount: agentTotal, color: 'blue', info: '已合并 Codex、Claude Code 和共享文件。' },
  { id: 'apps', label: '应用程序', amount: 96800, color: 'purple', info: '安装在本机的应用及配套资源。' },
  { id: 'docs', label: '文稿与媒体', amount: 152400, color: 'mint', info: '个人文稿、照片和影音素材，已排除归入 Agent 的文件。' },
  { id: 'system', label: '系统与其他', amount: 70600, color: 'orange', info: '系统文件、快照与未分类数据。' },
] as const
export type Category = typeof categories[number]['id']
export const used = categories.reduce((n, item) => n + item.amount, 0)
export const available = capacity - used
export const distribution = [...categories,
  { id: 'free', label: '可用空间', amount: available, color: 'neutral' },
] as const

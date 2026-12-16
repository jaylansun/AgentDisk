import { size, sources, type CleanupSource, type Insights, type Purpose, type RiskLevel, type Source, type Subset } from './model'

export type Action = 'tasks' | 'logs' | 'media' | 'sessions' | 'timeline' | 'category' | 'safe'
export type Suggestion = {
  action: Action, title: string, detail: string, label: string, amount: number, level?: RiskLevel,
  source?: Source, subset?: Subset, category?: Purpose,
}

// Explanations are tied to on-disk purpose. Eligibility always comes from the native policy.
export const purposes: Record<string, [string, string, string]> = {
  working: ['任务工作文件', 'work 和 tmp 可能包含唯一的源码和原始素材。先看交付物，再决定是否还需要编辑。', 'blue'],
  outputs: ['交付物', 'outputs 中的最终文件单独保留，清理工作目录时不会选中。', 'mint'],
  sessions: ['会话记录', '用于继续对话。单独移走记录可能影响会话索引，请在原应用中管理。', 'purple'],
  archives: ['归档会话', '归档内容仍可用来回顾任务。请在 Codex 核对是否还需要。', 'purple'],
  tools: ['工具输出', '工具返回的大段内容可能被 Claude Code 会话引用，请先核对对应项目。', 'orange'],
  generated: ['生成图片', '可能是生成结果的唯一副本。先导出要保留的图片，可用本机比对核对相同内容。', 'mint'],
  attachments: ['附件与粘贴内容', '对话可能引用原始素材。确认已另存再到原应用处理。', 'mint'],
  worktrees: ['Git 工作树', '可能含未提交的修改。请检查分支和本地改动后在原应用管理工作树。', 'blue'],
  shell: ['终端环境快照', '记录会话所用的终端环境。仅凭文件时间无法判断对应会话是否仍需要它。', 'orange'],
  logs: ['运行与调试日志', '排障时需要。仅有格式和位置均符合规则的历史日志可手选。', 'orange'],
  plugins: ['插件与资源', '可能包含正在使用的插件版本和依赖。请在对应 Agent 的插件管理中卸载。', 'purple'],
  settings: ['配置与个人设置', '可能包括登录、偏好、技能和记忆。保留这些文件以免丢失设置。', 'neutral'],
  databases: ['数据库与索引', '数据库、事务日志和共享内存文件需保持一致，单独移走可能损坏数据。', 'purple'],
  history: ['文件版本与备份', '回退编辑时可能用到，请先确认代码已提交或备份。', 'orange'],
  runtime: ['运行时与依赖', '任务会复用的运行环境。移走后可能需要重新下载或修复环境。', 'blue'],
  cache: ['缓存目录', '缓存目录也可能包含持久状态。一键清理仅处理已识别的可重建文件。', 'mint'],
  desktop: ['应用本地数据', '桌面应用的会话状态和本地存储。建议保留，卸载时可单独核对。', 'neutral'],
  linked: ['共享硬链接', '多个路径指向同一份文件。这里只计一次，移走其中一项不一定能腾出空间。', 'neutral'],
  other: ['其他文件', '尚未确认用途或来自自选目录。请在 Finder 核对，默认保留。', 'neutral'],
}

export function composition(values: Record<string, number>) {
  const labels: Record<string, string> = { image: '图片', video: '视频', audio: '音频', code: '代码', other: '其他' }
  return Object.entries(values).filter(([, bytes]) => bytes > 0).sort((a, b) => b[1] - a[1])
    .map(([key, bytes]) => labels[key] + ' ' + size(bytes)).join(' · ')
}

export function suggestions(data: Insights, source: CleanupSource, logs: { amount: number, count: number }) {
  const { tasks, media, pairs } = data
  const list: Suggestion[] = []
  if (source !== 'claude' && tasks.count) {
    const detail = tasks.delivered === tasks.count
      ? '已分开交付物 ' + size(tasks.outputs) + '。确认无需再编辑后，手选 work 或 tmp。'
      : tasks.delivered
        ? '先看有交付物的 ' + tasks.delivered + ' 个任务（工作文件 ' + size(tasks.deliveredAmount) + '），另有 ' + (tasks.count - tasks.delivered) + ' 个交付目录为空。'
        : '交付目录为空，工作文件可能是唯一副本。请先检查并备份。'
    list.push({ action: 'tasks', source: 'codex', level: 'danger', amount: tasks.amount,
      title: tasks.count + ' 个旧任务的工作文件', detail, label: '核对任务' })
  }
  if (source !== 'claude' && media.count) {
    list.push(pairs.copies ? {
      action: 'media', source: 'codex', amount: pairs.working,
      title: pairs.copies + ' 份可能重复的工作文件', label: '本机比对',
      detail: '同任务的交付物中有同大小媒体。内容一致后，才可手选工作副本。',
    } : {
      action: 'media', source: 'codex', amount: media.amount,
      title: media.groups + ' 组同大小的媒体', label: '查看线索',
      detail: '涉及 ' + media.count + ' 份文件，没有可与独立交付物核对的旧任务副本。仅供查看。',
    })
  }
  if (logs.count) list.push({ action: 'logs', amount: logs.amount, level: 'caution',
    title: logs.count + ' 份历史日志', label: '选择日志', detail: '用于排查运行问题。近期没有故障需要追查时，可手选移走。' })

  const review: Suggestion[] = []
  for (const key of ['codex', 'claude'] as const) {
    if (source !== 'all' && source !== key) continue
    const stats = data.sessions[key]
    const prefix = sources[key].label
    if (stats.archivedCount) review.push({ action: 'sessions', source: key, subset: 'archived',
      title: stats.archivedCount + ' 个会话含归档记录', label: '查看归档', amount: stats.archived,
      detail: '这些记录仍占空间。请在 ' + prefix + ' 里管理，避免损坏会话索引。' })
    if (stats.inactiveCount) review.push({ action: 'sessions', source: key, subset: 'inactive',
      title: stats.inactiveCount + ' 个会话长期未写入', label: '查看会话', amount: stats.inactive,
      detail: '超过 30 天没有新写入。仍需继续的对话可以标为保留。' })
    if (!stats.inactiveCount && !stats.archivedCount && stats.amount > 0 && stats.amount > stats.saved) {
      review.push({ action: 'sessions', source: key, subset: '',
        title: prefix + ' 会话记录', label: '查看会话', amount: stats.amount,
        detail: '最大会话占 ' + size(stats.largest) + '。需要继续对话时，请保留记录和索引。' })
    }
  }
  if (source !== 'claude' && (tasks.recentCount || tasks.held)) {
    review.push({ action: 'timeline', source: 'codex', title: '保留中的任务文件', label: '查看任务',
      amount: tasks.recent + tasks.held, detail: '含近期写入、已标记保留或无法完整核对的工作目录。可查看任务构成。' })
  }
  const useful = ['tools', 'worktrees', 'generated', 'history', 'plugins', 'databases', 'runtime', 'attachments', 'shell']
  for (const row of data.breakdown) {
    if (!row.amount || (source !== 'all' && source !== row.source) || !useful.includes(row.family)) continue
    const [title, detail] = purposes[row.family]
    review.push({ action: 'category', category: row, source: row.source, title, detail,
      amount: row.amount, label: '查看文件' })
  }
  const prioritized = review.sort((a, b) => b.amount - a.amount)
  return [...list, ...prioritized.slice(0, 3)]
}

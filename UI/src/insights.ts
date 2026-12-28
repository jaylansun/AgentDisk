import { size, sources, type CleanupSource, type Insights, type OldTask, type PictureKind, type Purpose, type RiskLevel, type Source, type Subset } from './model'

export type Action = 'tasks' | 'logs' | 'media' | 'sessions' | 'timeline' | 'category' | 'safe' | PictureKind
export type Suggestion = {
  action: Action, title: string, detail: string, label: string, amount: number, level?: RiskLevel,
  source?: Source, subset?: Subset, category?: Purpose, delivered?: boolean, status?: string,
}

// Explanations are tied to on-disk purpose. Eligibility always comes from the native policy.
export const purposes: Record<string, [string, string, string]> = {
  working: ['任务工作文件', 'work 和 tmp 可能包含唯一的源码和原始素材。先看交付物，再决定是否还需要编辑。', 'blue'],
  outputs: ['交付物', 'outputs 中的最终文件单独保留，清理工作目录时不会选中。', 'mint'],
  sessions: ['会话记录', '可按标题、时间和大小核对。移走本地记录后可能无法继续对话，原应用仍可能显示标题。', 'purple'],
  archives: ['归档会话', '可在会话中心按标题核对归档，移走后可能无法继续对话。', 'purple'],
  tools: ['工具输出', '工具返回的大段内容可能被 Claude Code 会话引用，请先核对对应项目。', 'orange'],
  generated: ['生成图片', '可能是唯一原图。可预览默认目录内的图片，确认已经另存或不再需要后再手选。', 'mint'],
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
  const labels: Record<string, string> = { image: '图片', video: '视频', audio: '音频', code: '代码', editable: '可编辑文件', other: '其他' }
  return Object.entries(values).filter(([, bytes]) => bytes > 0).sort((a, b) => b[1] - a[1])
    .map(([key, bytes]) => labels[key] + ' ' + size(bytes)).join(' · ')
}

export function taskAdvice(task: OldTask) {
  if (task.pinned) return '已标记保留，工作文件和临时文件都不会进入清理清单。'
  if (!task.kept) return '建议保留。交付目录为空，工作文件可能是唯一副本。'
  if (task.frames) return '先看 ' + size(task.frames) + ' 连续图片。确认成片无误后，可逐组检查，保留其余文件。'
  if (task.recent) return '近期仍有写入，建议保留，避免中断任务。'
  if (!task.files) return '目录受保护或无法完整核实，保留全部文件。'
  const original = task.roles.work === 'original' || task.roles.tmp === 'original'
  if (task.temporary) return '先核对临时目录里的 ' + size(task.temporary) + ' 媒体文件。' +
    (original ? '工作目录里有代码或可编辑文件，建议保留。' : '请确认成品完整且无需继续编辑。')
  if (original) return '建议保留代码和可编辑文件，之后修改成品还可能用到。'
  if (task.roles.work === 'media') return '这里可能有原始素材。确认已备份且无需再编辑后，再考虑移走。'
  return '用途未确认，建议保留。'
}

export function suggestions(data: Insights, source: CleanupSource, logs: { amount: number, count: number }) {
  const { tasks, media, pairs, pictures: { frames, generated } } = data
  const list: Suggestion[] = []
  const more: Suggestion[] = []
  if (source === 'all' || source === 'codex') {
    if (frames.count) list.push({
      action: 'frames', source: 'codex', amount: frames.amount,
      title: frames.groups + ' 组连续图片', label: '预览核对',
      status: frames.reviewable ? '逐组核对' : '仅预览',
      detail: frames.count.toLocaleString() + ' 张连续编号的图片，可能是渲染中间帧。' +
        (frames.reviewable ? '若已导出成片且无需重新编辑，可手选核对。' : '近期写入或受保护的图片仅供查看。'),
    })
    if (generated.count) list.push({
      action: 'generated', source: 'codex', amount: generated.amount,
      title: generated.count.toLocaleString() + ' 张 AI 生成图片', label: '预览图片',
      status: generated.reviewable ? '逐张核对' : '仅预览',
      detail: '可能是唯一原图。保留需要的版本，移走后会话中的图片链接可能失效。',
    })
    if (tasks.delivered) list.push({
      action: 'tasks', source: 'codex', level: 'danger', amount: tasks.deliveredAmount, delivered: true,
      title: tasks.delivered + ' 个已有交付物的旧任务', label: '核对任务',
      detail: (tasks.temporary ? '先核对临时目录里的 ' + size(tasks.temporary) + ' 媒体。' : '') +
        (tasks.originals ? '建议保留 ' + size(tasks.originals) + ' 代码和可编辑文件。' : '请确认无需再编辑。') +
        '交付物 ' + size(tasks.outputs) + ' 始终保留。',
    })
    if (tasks.count > tasks.delivered) (tasks.delivered ? more : list).push({
      action: 'tasks', source: 'codex', level: 'danger', amount: tasks.amount - tasks.deliveredAmount, delivered: false,
      title: (tasks.count - tasks.delivered) + ' 个未发现交付物的旧任务', label: '核对任务',
      detail: '建议保留。交付目录为空，工作文件可能是唯一副本。',
    })
    if (pairs.copies) list.push({
      action: 'media', source: 'codex', amount: pairs.working, status: '待比对',
      title: pairs.copies + ' 份可能重复的工作文件', label: '本机比对',
      detail: '同任务的交付物中有同大小媒体。内容一致后，才可手选工作副本。',
    })
    else if (media.count) more.push({
      action: 'media', source: 'codex', amount: media.amount, status: '待比对',
      title: media.groups + ' 组同大小的媒体', label: '查看线索',
      detail: '仅大小相同，可能包括连续帧。可在本机比对内容，保留原文件。',
    })
    if (tasks.recentCount || tasks.held) more.push({
      action: 'timeline', source: 'codex', title: '保留中的任务文件', label: '查看任务',
      amount: tasks.recent + tasks.held, detail: '含近期写入、已标记保留或无法完整核对的工作目录。可查看任务构成。',
    })
  }
  if (logs.count) list.push({ action: 'logs', amount: logs.amount, level: 'caution',
    title: logs.count + ' 份历史日志', label: '选择日志', detail: '用于排查运行问题。近期没有故障需要追查时，可手选移走。' })
  for (const key of ['codex', 'claude'] as const) {
    if (source !== 'all' && source !== key) continue
    const stats = data.sessions[key]
    if (stats.dormantCount) list.push({
      action: 'sessions', source: key, subset: 'dormant', amount: stats.dormant, status: '逐条核对',
      title: stats.dormantCount + ' 个会话长期未写入', label: '查看会话',
      detail: '超过 30 天没有新写入，含归档。按标题和时间确认哪些对话还需要继续。',
    })
    if (stats.archivedCount) more.push({ action: 'sessions', source: key, subset: 'archived',
      title: stats.archivedCount + ' 个会话含归档记录', label: '查看归档', amount: stats.archived,
      detail: '仅统计归档文件，可能与长期未写入的会话重叠。移走记录后可能无法继续对话。' })
    if (!stats.dormantCount && stats.amount > stats.saved) {
      more.push({ action: 'sessions', source: key, subset: '',
        title: sources[key].label + ' 会话记录', label: '查看会话', amount: stats.amount,
        detail: '最大会话占 ' + size(stats.largest) + '。需要继续对话时，请保留记录和索引。' })
    }
  }
  const useful = ['tools', 'worktrees', 'history', 'plugins', 'databases', 'runtime', 'settings', 'attachments', 'shell']
  if (!generated.count) useful.push('generated')
  for (const row of data.breakdown) {
    if (!row.amount || (source !== 'all' && source !== row.source) || !useful.includes(row.family)) continue
    const [title, detail] = purposes[row.family]
    more.push({ action: 'category', category: row, source: row.source, title, detail,
      amount: row.amount, label: '查看文件' })
  }
  // Explanatory totals can overlap the actionable shortlist. Never add them to the safe amount.
  const bySize = (a: Suggestion, b: Suggestion) => b.amount - a.amount
  return [...list.sort(bySize), ...more.sort(bySize)]
}

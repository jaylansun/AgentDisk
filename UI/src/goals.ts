import { ref } from 'vue'
import type { DiskReport, DiskTopic, Eligible, MoveOutcome, Project, Projects } from './model'
import { topics } from './volume'

export const goalGiB = ref<number | ''>(10)
export const goalStart = ref<number | null>()
export const goalMoved = ref(0)
export function trackMove(result: MoveOutcome) {
  if (goalStart.value !== undefined && result.moved) goalMoved.value += result.amount
}
export const GIB = 1024 ** 3
export type Action = 'safe' | 'caution' | 'projects' | 'frames' | 'tasks' | DiskTopic
export type Step = { action: Action, title: string, note: string, amount: number, tier: 0 | 1 | 2 }

export function reviewable(project: Project) {
  return project.pinned ? 0 : project.folders.reduce((sum, f) => sum + (f.reason ? 0 : f.amount ?? 0), 0)
}

// Suggestions are display-only. Only the native grant can start a safe move.
// Project trees, Agent data and fixed quick-cache locations are protected by
// the volume policy. App totals, duplicate estimates and arbitrary files are
// never added to a plan. Work directories containing frame runs are excluded.
export function plan(goal: number, eligible: Eligible, disk?: DiskReport, projects?: Projects) {
  const options: Step[] = []
  const add = (action: Action, tier: Step['tier'], title: string, note: string, amount = 0) => {
    if (amount > 0) options.push({ action, title, note, amount, tier })
  }
  const insights = eligible.insights
  add('safe', 0, '可重建缓存', '可用顶部的一键清理，也可先查看明细。', eligible.quick?.all?.amount)
  add('caution', 1, 'Agent 历史日志', '可能需要保留排查问题的记录。', eligible.levels?.all.caution.amount)
  add('projects', 1, '暂时不用的开发项目', '逐项核对依赖和构建目录，恢复可能需要联网。',
    projects?.rows.reduce((total, p) => total + reviewable(p), 0))
  for (const { id, amount } of disk?.topics ?? []) {
    if (id === 'build' || id === 'cache' || id === 'logs' || id === 'installers')
      add(id, id === 'installers' ? 2 : 1, topics[id].title, topics[id].note, amount)
  }
  add('frames', 2, '任务中的连续图片', '逐组预览，保留交付物。移走后可能影响重新渲染。', insights?.pictures.frames.reviewable)
  add('tasks', 2, '旧任务的临时媒体', '仅核对已有交付物的临时目录。排除连续图片，保留工作目录和成品。', insights?.tasks.temporary)
  const steps: Step[] = []
  let amount = 0
  for (const item of options.sort((a, b) => a.tier - b.tier || b.amount - a.amount)) {
    if (amount >= goal) break
    steps.push(item)
    amount += item.amount
  }
  return { steps, amount, shortage: Math.max(0, goal - amount) }
}

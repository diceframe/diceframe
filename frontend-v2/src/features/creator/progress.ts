/** Studio run progress derived from the assistant task state. */
import type { AgentTask } from '@/api/assistant'

const ACTIVE_STATUSES = new Set(['running', 'paused', 'budget_reached', 'approval_required', 'interrupted'])

export type RunProgress = {
  active: boolean
  label: string
  percent: number
  meta: string
  paused: boolean
}

const EMPTY: RunProgress = { active: false, label: '', percent: 0, meta: '', paused: false }

export function runProgress(task: AgentTask | null | undefined, zh: boolean): RunProgress {
  if (!task || !ACTIVE_STATUSES.has(task.status)) return EMPTY
  const label = task.status === 'paused' ? (zh ? '已暂停' : 'Paused')
    : task.status === 'budget_reached' ? (zh ? '已达预算' : 'Budget reached')
      : task.status === 'approval_required' ? (zh ? '等待授权' : 'Approval required')
        : task.status === 'interrupted' ? (zh ? '已中断' : 'Interrupted')
          : (zh ? '正在写作' : 'Writing')
  const percent = task.total_steps
    ? Math.min(100, Math.round((task.completed_steps / task.total_steps) * 100))
    : task.token_budget
      ? Math.min(100, Math.round(((task.used_tokens || 0) / task.token_budget) * 100))
      : 10
  const parts: string[] = []
  if (task.total_steps) parts.push(`${task.completed_steps}/${task.total_steps}`)
  else if (task.completed_steps) parts.push(`${task.completed_steps} ${zh ? '步' : 'steps'}`)
  if (typeof task.used_tokens === 'number' && typeof task.token_budget === 'number') {
    parts.push(`${task.usage_complete === false ? '≥' : ''}${task.used_tokens}/${task.token_budget} tokens`)
  }
  return { active: true, label, percent, meta: parts.join(' · '), paused: task.status === 'paused' }
}
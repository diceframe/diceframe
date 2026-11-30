import { describe, expect, it } from 'vitest'
import { runProgress } from '../src/features/creator/progress'

describe('creator run progress', () => {
  it('is inactive without a running task', () => {
    expect(runProgress(null, true).active).toBe(false)
    expect(runProgress({ status: 'completed', completed_steps: 3 }, false).active).toBe(false)
  })

  it('tracks steps when the task reports a total', () => {
    const run = runProgress({ status: 'running', completed_steps: 2, total_steps: 8, used_tokens: 1200, token_budget: 8000 }, true)
    expect(run).toMatchObject({ active: true, label: '正在写作', percent: 25, paused: false })
    expect(run.meta).toContain('2/8')
    expect(run.meta).toContain('1200/8000 tokens')
  })

  it('falls back to the token budget when there are no steps', () => {
    const run = runProgress({ status: 'running', completed_steps: 1, used_tokens: 500, token_budget: 2000 }, false)
    expect(run.percent).toBe(25)
    expect(run.meta).toBe('1 steps · 500/2000 tokens')
  })

  it('marks a paused run and unknown usage', () => {
    const run = runProgress({ status: 'paused', completed_steps: 0, used_tokens: 10, token_budget: 100, usage_complete: false }, true)
    expect(run.label).toBe('已暂停')
    expect(run.paused).toBe(true)
    expect(run.meta).toContain('≥10/100')
  })

  it('caps the percentage at 100', () => {
    expect(runProgress({ status: 'running', completed_steps: 9, total_steps: 8 }, false).percent).toBe(100)
  })
})
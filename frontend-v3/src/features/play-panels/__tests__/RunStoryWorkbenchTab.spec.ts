import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { i18n } from '@/lib/i18n'
import RunStoryWorkbenchTab from '../RunStoryWorkbenchTab.vue'

describe('RunStoryWorkbenchTab', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('disables plan generation when adventure_bound is true', () => {
    const wrapper = mount(RunStoryWorkbenchTab, {
      props: {
        data: { ok: true, run_id: 'r1', adventure_bound: true, story: {}, finale: { status: 'playing' } },
        isGm: true,
        busy: false,
      },
      global: { plugins: [i18n] },
    })
    expect(wrapper.find('[data-testid="run-story-adventure-bound-hint"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="run-story-generate-plan-btn"]').attributes('disabled')).toBeDefined()
  })

  it('renders plan draft preview and emits adopt-plan with run_id, revision, plan, source', async () => {
    const draftPlan = {
      theme: '雾港调查',
      party_goal: '查清失踪真相',
      scenes: [{ id: 's1', title: '码头抵达', objective: '询问守夜人' }],
    }
    const wrapper = mount(RunStoryWorkbenchTab, {
      props: {
        data: { ok: true, run_id: 'r1', adventure_bound: false, story: { revision: 2 }, finale: { status: 'playing' } },
        isGm: true,
        busy: false,
        planDraft: { run_id: 'r1', revision: 2, source: 'ai_original', plan: draftPlan },
      },
      global: { plugins: [i18n] },
    })

    expect(wrapper.find('[data-testid="run-story-plan-draft"]').text()).toContain('雾港调查')
    await wrapper.find('[data-testid="run-story-adopt-plan-btn"]').trigger('click')
    expect(wrapper.emitted('adopt-plan')?.[0]).toEqual([
      { run_id: 'r1', revision: 2, source: 'ai_original', plan: draftPlan },
    ])

    await wrapper.find('[data-testid="run-story-discard-plan-btn"]').trigger('click')
    expect(wrapper.emitted('discard-plan')).toBeTruthy()
  })

  it('emits structured advance payload with confirmed: true and evidence rounds', async () => {
    const wrapper = mount(RunStoryWorkbenchTab, {
      props: {
        data: {
          ok: true,
          run_id: 'r1',
          adventure_bound: false,
          story: {
            revision: 3,
            current_id: 's1',
            possible_next_nodes: [{ id: 's2', name: '灯塔密室' }],
            plan: {
              theme: '雾港调查',
              scenes: [
                { id: 's1', title: '码头', objective: '调查', next_ids: ['s2'] },
                { id: 's2', title: '灯塔密室', objective: '对峙', next_ids: [] },
              ],
            },
          },
          finale: { status: 'playing' },
        },
        isGm: true,
        busy: false,
        latestRound: 4,
      },
      global: { plugins: [i18n] },
    })

    await wrapper.find('[data-testid="run-story-advance-s2"]').trigger('click')
    expect(wrapper.emitted('advance-scene')?.[0]).toEqual([
      {
        run_id: 'r1',
        confirmed: true,
        candidate: {
          format_version: 1,
          run_id: 'r1',
          revision: 3,
          from_id: 's1',
          to_id: 's2',
          evidence_rounds: [4],
        },
      },
    ])
  })

  it('does not render invalid advance buttons on a terminal scene with no next_ids', () => {
    const wrapper = mount(RunStoryWorkbenchTab, {
      props: {
        data: {
          ok: true,
          run_id: 'r1',
          adventure_bound: false,
          story: {
            revision: 3,
            current_id: 's2',
            plan: {
              theme: '雾港调查',
              scenes: [
                { id: 's1', title: '码头', objective: '调查', next_ids: ['s2'] },
                { id: 's2', title: '终局', objective: '收尾', next_ids: [] },
              ],
            },
          },
          finale: { status: 'playing' },
        },
        isGm: true,
        busy: false,
      },
      global: { plugins: [i18n] },
    })
    expect(wrapper.find('[data-testid="run-story-advance-s1"]').exists()).toBe(false)
  })

  it('drives the full finale pipeline: blockers, intermission, prepare, generate, save materials, commit, cancel, and ended export', async () => {
    // 1. Playing with blockers & pending growth
    const blocked = mount(RunStoryWorkbenchTab, {
      props: {
        data: {
          ok: true,
          run_id: 'r1',
          blockers: ['combat: finish combat first'],
          growth: { supported: true, pending: [{ actor_uid: 'p1', label: '侦查' }] },
          finale: { status: 'playing' },
        },
        isGm: true,
        busy: false,
      },
      global: { plugins: [i18n] },
    })
    expect(blocked.find('[data-testid="run-story-blockers"]').text()).toContain('combat')
    expect(blocked.find('[data-testid="run-story-prepare-btn"]').attributes('disabled')).toBeDefined()
    expect(blocked.find('[data-testid="run-story-export-btn"]').attributes('disabled')).toBeDefined()
    expect(blocked.find('[data-testid="run-story-intermission-btn"]').attributes('disabled')).toBeDefined()

    // 2. Preparing state: generate finale, save materials, commit, cancel
    const preparing = mount(RunStoryWorkbenchTab, {
      props: {
        data: {
          ok: true,
          run_id: 'r1',
          finale: {
            status: 'preparing',
            id: 'job-1',
            revision: 1,
            epilogue: '已保存尾声',
            recap: '已保存回顾',
            gm_notes: '',
          },
        },
        isGm: true,
        busy: false,
      },
      global: { plugins: [i18n] },
    })
    await preparing.find('[data-testid="run-story-generate-finale-btn"]').trigger('click')
    expect(preparing.emitted('generate-finale')?.[0]).toEqual(['job-1'])

    // Already saved and clean -> commit enabled
    await preparing.find('[data-testid="run-story-commit-finale-btn"]').trigger('click')
    expect(preparing.emitted('commit-finale')?.[0]).toEqual([
      { run_id: 'r1', job_id: 'job-1', job_revision: 1, confirmed: true },
    ])

    // Editing triggers save-materials with updated text
    await preparing.find('[data-testid="run-story-epilogue-input"]').setValue('新尾声')
    await preparing.find('[data-testid="run-story-save-materials-btn"]').trigger('click')
    expect(preparing.emitted('save-materials')?.[0]).toEqual([
      { run_id: 'r1', job_id: 'job-1', job_revision: 1, epilogue: '新尾声', recap: '已保存回顾', gm_notes: '' },
    ])

    await preparing.find('[data-testid="run-story-cancel-finale-btn"]').trigger('click')
    expect(preparing.emitted('cancel-finale')?.[0]).toEqual(['job-1'])

    // 3. Ended state enables export
    const ended = mount(RunStoryWorkbenchTab, {
      props: {
        data: {
          ok: true,
          run_id: 'r1',
          finale: { status: 'ended', epilogue: '终局', recap: '回顾' },
        },
        isGm: false,
        busy: false,
      },
      global: { plugins: [i18n] },
    })
    expect(ended.find('[data-testid="run-story-export-btn"]').attributes('disabled')).toBeUndefined()
    await ended.find('[data-testid="run-story-export-btn"]').trigger('click')
    expect(ended.emitted('export')).toBeTruthy()
  })
})

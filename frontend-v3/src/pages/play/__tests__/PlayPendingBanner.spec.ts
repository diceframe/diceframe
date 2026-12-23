import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  pushDecision: vi.fn(),
  generateText: vi.fn(),
  toastError: vi.fn(),
}))

vi.mock('@/api/endpoints', () => ({
  gamesApi: {},
  generationApi: { generateText: mocks.generateText },
}))

vi.mock('@/features/rulesets/api', () => ({
  playDeepApi: { pushDecision: mocks.pushDecision },
}))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ error: mocks.toastError, success: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}))

import PlayPendingBanner from '../PlayPendingBanner.vue'
import { i18n } from '@/lib/i18n'

function pendingGame() {
  return {
    run_id: 'run-1',
    round_number: 2,
    scene: 'Arkham Library',
    pending_push_decisions: [{
      check_id: 'c1',
      actor_uid: 'gm',
      skill: 'Library Use',
      push: { schema_version: 1, status: 'pending', run_id: 'run-1', round: 2, revision: 0 },
    }],
  }
}

describe('PlayPendingBanner self-GM quick Push', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    mocks.pushDecision.mockReset()
    mocks.generateText.mockReset()
    mocks.toastError.mockReset()
  })

  it('shows one-step inputs, suggests risk with AI, and submits the atomic self operation', async () => {
    mocks.generateText.mockResolvedValue({ ok: true, text: 'The alarm draws a guard.' })
    mocks.pushDecision.mockResolvedValue({ ok: true })
    const wrapper = mount(PlayPendingBanner, {
      props: {
        gameKey: 'g1',
        game: pendingGame() as never,
        actorId: 'gm',
        isGm: true,
        pushQuickConfirm: true,
      },
      global: { plugins: [i18n] },
    })

    expect(wrapper.text()).toContain(i18n.global.t('pushQuickHint'))
    const inputs = wrapper.findAll('input')
    const riskInput = wrapper.find('textarea')
    expect(inputs.length).toBeGreaterThan(0)
    expect(riskInput.exists()).toBe(true)
    await inputs[0]!.setValue('Search the old newspaper seams')
    const aiButton = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('pushQuickAiBtn')))
    expect(aiButton).toBeTruthy()
    await aiButton!.trigger('click')
    await flushPromises()
    expect((riskInput.element as HTMLTextAreaElement).value).toBe('The alarm draws a guard.')

    const confirm = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('pushConfirmBtn')))
    expect(confirm).toBeTruthy()
    await confirm!.trigger('click')
    await flushPromises()
    expect(mocks.pushDecision).toHaveBeenCalledWith('g1', 'c1', 'self', expect.objectContaining({
      reason: 'Search the old newspaper seams',
      consequence: 'The alarm draws a guard.',
      expected_revision: 0,
    }))
  })

  it('keeps the original multi-step controls when the preference is off', () => {
    const wrapper = mount(PlayPendingBanner, {
      props: {
        gameKey: 'g1',
        game: pendingGame() as never,
        actorId: 'gm',
        isGm: true,
        pushQuickConfirm: false,
      },
      global: { plugins: [i18n] },
    })
    expect(wrapper.text()).not.toContain(i18n.global.t('pushQuickHint'))
    expect(wrapper.findAll('button').some(btn => btn.text().includes(i18n.global.t('pushRequestBtn')))).toBe(true)
  })
})

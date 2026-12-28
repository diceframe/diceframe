import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import PersonalPerceptionBanner from '../PersonalPerceptionBanner.vue'
import Coc7StatusPanel from '@/features/rulesets/coc7/Coc7StatusPanel.vue'
import { perceptionApi } from '@/api/modules/perception'
import { coc7Api } from '@/api/modules/coc7'

vi.mock('@/api/modules/perception', () => ({
  perceptionApi: {
    get: vi.fn(),
    setReadableMode: vi.fn(),
  },
}))

vi.mock('@/api/modules/coc7', () => ({
  coc7Api: {
    getStatus: vi.fn(),
    getCarryover: vi.fn(),
  },
}))

enableAutoUnmount(afterEach)
const percMock = vi.mocked(perceptionApi)
const coc7Mock = vi.mocked(coc7Api)

beforeEach(() => {
  vi.resetAllMocks()
})

describe('PersonalPerceptionBanner (Stage B personal perception)', () => {
  it('renders nothing when seat has zero active overlays', async () => {
    percMock.get.mockResolvedValueOnce({
      ok: true,
      perception: { schema_version: 1, viewer_uid: 'player_a', readable_mode: false, overlays: [] },
    })
    const wrapper = mount(PersonalPerceptionBanner, {
      props: { gameKey: 'ferry', activeUserId: 'player_a' },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="personal-perception-banner"]').exists()).toBe(false)
  })

  it('toggles readable mode to reveal reality anchor without mutating original overlay', async () => {
    percMock.get.mockResolvedValueOnce({
      ok: true,
      perception: {
        schema_version: 1,
        viewer_uid: 'player_a',
        readable_mode: false,
        overlays: [
          {
            overlay_id: 'ov1',
            actor_uid: 'player_a',
            round: 3,
            kind: 'madness_hallucination',
            distorted_text: 'The lantern drips ink.',
            reality_anchor: 'The oil lantern flickers in the wind.',
            source_reason: 'temporary_insanity',
            active: true,
            created_at: '2026-12-27T00:00:00Z',
          },
        ],
      },
    })
    percMock.setReadableMode.mockResolvedValueOnce({ ok: true, readable_mode: true })

    const wrapper = mount(PersonalPerceptionBanner, {
      props: { gameKey: 'ferry', activeUserId: 'player_a' },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('The lantern drips ink.')

    const sw = wrapper.findComponent({ name: 'DfSwitch' })
    sw.vm.$emit('update:modelValue', true)
    await flushPromises()
    expect(percMock.setReadableMode).toHaveBeenCalledWith('ferry', true, undefined)
    expect(wrapper.text()).toContain('The oil lantern flickers in the wind.')
  })
})

describe('Coc7StatusPanel (Stage B sanity & carryover)', () => {
  it('displays daily sanity threshold, madness state, and carryover export modal', async () => {
    coc7Mock.getStatus.mockResolvedValueOnce({
      ok: true,
      coc7: {
        runtime_id: 'coc7:advanced',
        runtime_version: 1,
        branch_epoch: 0,
        sanity: {
          player_a: {
            actor_uid: 'player_a',
            sanity: 40,
            max_sanity: 94,
            game_day: 1,
            day_start_san: 50,
            daily_loss: 10,
            indefinite_threshold: 10,
            madness_state: 'indefinite_insanity',
            permanent_insanity: false,
            deceased: false,
            bout: null,
            phobias: ['thalassophobia'],
            manias: [],
            mythos_habituation: { deep_one: 6 },
          },
        },
      },
    })
    coc7Mock.getCarryover.mockResolvedValueOnce({
      ok: true,
      carryover: {
        schema_version: 1,
        source_run_id: 'r1',
        target_campaign_id: '',
        exported_at: '2026-12-27T00:00:00Z',
        investigator: { character_id: 'char_alpha' },
        coc7_carryover: {
          phobias: ['thalassophobia'],
          manias: [],
          mythos_habituation: { deep_one: 6 },
          permanent_insanity: false,
          madness_state: 'indefinite_insanity',
          therapy_sessions: 0,
        },
        growth_history: [],
        stripped_categories: ['investigation_grants', 'private_notes'],
      },
    })

    const wrapper = mount(Coc7StatusPanel, {
      props: { gameKey: 'ferry', activeUserId: 'player_a', enabled: true },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="coc7-status-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="coc7-madness-state"]').text()).not.toContain('indefinite_insanity')
    expect(wrapper.text()).toContain('thalassophobia')

    await wrapper.get('[data-testid="coc7-carryover-btn"]').trigger('click')
    await flushPromises()
    expect(coc7Mock.getCarryover).toHaveBeenCalledWith('ferry', 'player_a', undefined)
  })
})

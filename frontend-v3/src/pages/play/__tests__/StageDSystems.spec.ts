import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import InteractivePuzzlePanel from '../InteractivePuzzlePanel.vue'
import { ApiError } from '@/api/apiError'
import { stageDApi } from '@/api/modules/stageD'

vi.mock('@/api/modules/stageD', () => ({
  stageDApi: {
    getPuzzles: vi.fn(),
    attemptPuzzle: vi.fn(),
    getPersonalEpilogue: vi.fn(),
  },
}))

enableAutoUnmount(afterEach)
const apiMock = vi.mocked(stageDApi)

beforeEach(() => {
  vi.resetAllMocks()
})

describe('InteractivePuzzlePanel (Stage D puzzles & personal epilogue)', () => {
  it('renders nothing when no puzzles are registered', async () => {
    apiMock.getPuzzles.mockResolvedValueOnce({ ok: true, puzzles: [] })
    const wrapper = mount(InteractivePuzzlePanel, {
      props: { gameKey: 'ferry', players: [], activeUserId: 'player_a' },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="interactive-puzzle-panel"]').exists()).toBe(false)
  })

  it('submits answer, handles feedback, and loads personal epilogue dossier', async () => {
    apiMock.getPuzzles.mockResolvedValue({
      ok: true,
      puzzles: [
        {
          puzzle_id: 'safe_dial',
          kind: 'code_lock',
          title: 'Harbor Safe',
          prompt: 'Enter code',
          options: [],
          max_attempts: 3,
          attempts_used: 0,
          status: 'active',
          solved_by: '',
        },
      ],
    })
    apiMock.attemptPuzzle.mockRejectedValueOnce(new ApiError('unavailable', 409, 'reward_unavailable'))
    apiMock.attemptPuzzle.mockResolvedValueOnce({
      ok: true,
      solved: true,
      already_solved: false,
      status: 'solved',
      reward_granted: true,
    })
    apiMock.getPersonalEpilogue.mockResolvedValueOnce({
      ok: true,
      epilogue: {
        schema_version: 1,
        generated_at: '2026-12-27T00:00:00Z',
        viewer_uid: 'player_a',
        character_id: 'c_a',
        character_name: 'Alpha',
        status_summary: { hp: 12, max_hp: 12, sanity: 46, max_sanity: 94, madness_state: 'sane', permanent_insanity: false, deceased: false },
        discovered_evidence: [
          {
            item_id: 'stub_17',
            title: 'Ticket Stub #17',
            source_location: 'Dock',
            source_round: 2,
            facets: [{ facet_id: 'front', label: 'Front', text: 'Stamp #17', acquisition_mode: 'discovery' }],
            private_notes: [],
          },
        ],
        perception_memories: [],
        solved_puzzles: [{ puzzle_id: 'safe_dial', title: 'Harbor Safe', kind: 'code_lock' }],
        remote_messages_count: 1,
      },
    })

    const wrapper = mount(InteractivePuzzlePanel, {
      props: {
        gameKey: 'ferry',
        activeUserId: 'player_a',
        players: [{ user_id: 'player_a', character_name: 'Alpha' } as never],
      },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="puzzle-item-safe_dial"]').text()).toContain('Harbor Safe')

    const input = wrapper.findComponent({ name: 'DfInput' })
    input.vm.$emit('update:modelValue', '17B7')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.find('[data-testid="puzzle-error-safe_dial"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="puzzle-locked-safe_dial"]').exists()).toBe(false)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(apiMock.attemptPuzzle).toHaveBeenCalledTimes(2)
    expect(apiMock.attemptPuzzle).toHaveBeenCalledWith('ferry', 'safe_dial', '17B7', undefined)
    expect(wrapper.find('[data-testid="puzzle-solved-safe_dial"]').exists()).toBe(true)

    await wrapper.get('[data-testid="personal-epilogue-btn"]').trigger('click')
    await flushPromises()
    expect(apiMock.getPersonalEpilogue).toHaveBeenCalledWith('ferry', undefined)
  })

  it('parses matching answers into key-value object and shows standalone epilogue when finale active (review P1-7/8)', async () => {
    apiMock.getPuzzles.mockResolvedValue({
      ok: true,
      puzzles: [
        {
          puzzle_id: 'match_1',
          kind: 'matching',
          title: 'Match Symbols',
          prompt: 'Pair keys',
          options: [],
          max_attempts: 2,
          attempts_used: 0,
          status: 'active',
          solved_by: '',
        },
      ],
    })
    apiMock.attemptPuzzle.mockResolvedValueOnce({
      ok: true,
      solved: false,
      status: 'locked',
      attempts_remaining: 0,
    })
    const wrapper = mount(InteractivePuzzlePanel, {
      props: {
        gameKey: 'ferry',
        activeUserId: 'player_a',
        players: [{ user_id: 'player_a', character_name: 'Alpha' } as never],
      },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    const input = wrapper.findComponent({ name: 'DfInput' })
    input.vm.$emit('update:modelValue', 'A=1, B=2')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(apiMock.attemptPuzzle).toHaveBeenCalledWith('ferry', 'match_1', { A: '1', B: '2' }, undefined)
    expect(wrapper.find('[data-testid="puzzle-locked-match_1"]').exists()).toBe(true)

    // Standalone epilogue reachable even when puzzles=[] in finale rooms.
    apiMock.getPuzzles.mockResolvedValueOnce({ ok: true, puzzles: [] })
    const finaleWrapper = mount(InteractivePuzzlePanel, {
      props: {
        gameKey: 'ferry',
        activeUserId: 'player_a',
        players: [{ user_id: 'player_a', character_name: 'Alpha' } as never],
        showEpilogueStandalone: true,
      },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    expect(finaleWrapper.find('[data-testid="personal-epilogue-btn"]').exists()).toBe(true)
  })
})

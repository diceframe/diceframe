import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import type { CheckResult, GameDetail, LogEntry, PlayerSeat, StorySequence } from '@/api/types'
import { i18n } from '@/lib/i18n'
import PlayChronicle from '../PlayChronicle.vue'
import { isOptimisticActionSubmitted } from '../playAdventureHelpers'
import { logAdvancedAheadOfDetail, resolveActiveRoundNumber } from '../playLoadSync'
import { mergePendingRoundActions } from '../usePlayChronicleMotion'

function makeDetail(overrides: Partial<GameDetail> = {}): GameDetail {
  return {
    game_key: 'demo|g1|bot',
    run_id: 'run-1',
    world_name: 'Bell Harbor',
    scene: 'Old Pier',
    state: 'active_action',
    round_number: 5,
    players: [],
    multiplayer: { submitted_actions: [] },
    round_check_results: [],
    manual_rolls: [],
    ...overrides,
  } as GameDetail
}

const PLAYERS: PlayerSeat[] = [
  { user_id: 'u1', character_name: '艾琳' } as PlayerSeat,
  { user_id: 'u2', character_name: '鲍勃' } as PlayerSeat,
]

describe('PlayChronicle turn-settlement order and anti-flicker', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('keeps strict vertical order with zero duplicate actions, phantom thinking card, or late trailing stream card across settlement', async () => {
    const checkR5: CheckResult = {
      check_id: 'chk-r5',
      actor_uid: 'u1',
      actor_name: '艾琳',
      label: '调查古钟',
      dice: '1d20',
      roll: 16,
      total: 18,
      dc: 12,
      verdict_code: 'success',
    }
    const baseLog: LogEntry[] = [
      {
        round: 4,
        actions: [{ user_id: 'u1', character_name: '艾琳', text: '走近渡口' }],
        gm_response: '渡口笼罩在灰雾里。',
      },
    ]

    const wrapper = mount(PlayChronicle, {
      props: {
        gameKey: 'demo|g1|bot',
        game: makeDetail({
          state: 'active_judgment',
          round_number: 5,
          multiplayer: {
            submitted_actions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }],
          },
          round_check_results: [checkR5],
        }),
        log: baseLog,
        players: PLAYERS,
        actorId: 'u1',
        gmTitle: 'DM',
        busy: true,
        optimisticAction: { user_id: 'u1', character_name: '艾琳', text: '我调查古钟', round_number: 5 },
        submittedActions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }],
        liveNarration: '钟声低沉地回荡，渡口恢复寂静。',
        liveStory: null,
      },
      global: { plugins: [createPinia(), i18n] },
    })

    // Step 1 (Streaming): R4 -> Player Action -> Check Card -> Live GM Stream (monotonic order!)
    const streamingHtml = wrapper.html()
    const iR4 = streamingHtml.indexOf('渡口笼罩在灰雾里。')
    const iAction = streamingHtml.indexOf('我调查古钟')
    const iCheck = streamingHtml.indexOf('调查古钟')
    const iLive = streamingHtml.indexOf('钟声低沉地回荡')
    expect(iR4).toBeGreaterThan(-1)
    expect(iAction).toBeGreaterThan(iR4)
    expect(iCheck).toBeGreaterThan(iAction)
    expect(iLive).toBeGreaterThan(iCheck)

    // Step 2 (Realistic torn settlement — P1-1):
    // log commits R5, liveNarration clears, BUT `game` STILL lags at round 5 with
    // `state: 'active_judgment'`, old submitted_actions & round_check_results,
    // optimisticAction wasn't cleared yet, AND `busy` (POST /action) is STILL true!
    const committedLog: LogEntry[] = [
      ...baseLog,
      {
        round: 5,
        actions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }],
        check_results: [checkR5],
        gm_response: '钟声低沉地回荡，渡口恢复寂静。',
      },
    ]
    await wrapper.setProps({
      game: makeDetail({
        state: 'active_judgment', // real backend snapshot before detail catches up!
        round_number: 5,
        multiplayer: {
          submitted_actions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }],
        },
        round_check_results: [checkR5],
      }),
      log: committedLog,
      busy: true,
      optimisticAction: { user_id: 'u1', character_name: '艾琳', text: '我调查古钟', round_number: 5 },
      submittedActions: [{ user_id: 'u1', character_name: '艾琳', text: '我调查古钟' }],
      liveNarration: '',
    })
    await nextTick()

    const settledText = wrapper.text()
    // Player action must appear ONCE (inside R5, NEVER duplicated below R5 GM narration!)
    expect(settledText.split('我调查古钟').length - 1).toBe(1)
    // Phantom "GM · thinking" skeleton card must NOT pop up below the committed round!
    expect(wrapper.find('[data-testid="gm-thinking-card"]').exists()).toBe(false)
    // Cards settled from live stream omit re-entrance blink animation
    const round5Section = wrapper.get('section[data-round="5"]')
    expect(round5Section.findAll('.df-chronicle-enter')).toHaveLength(0)

    // Step 3 (Late trailing SSE/P2P delta arriving right after commit — P1-3):
    // must be suppressed AND emit `clear-live` so parent drops dirty buffer before next turn!
    await wrapper.setProps({
      game: makeDetail({ state: 'active_action', round_number: 6 }),
      busy: false,
      optimisticAction: null,
      submittedActions: [],
      liveNarration: '渡口恢复寂静。',
    })
    await nextTick()
    expect(wrapper.text().split('渡口恢复寂静。').length - 1).toBe(1)
    expect(wrapper.emitted('clear-live')).toBeTruthy()

    // Parent honors `clear-live` and clears liveNarration; next non-streamed round 6 still
    // animates cleanly (trailing chunk must NOT poison `hadLiveStreamInTurn`!).
    await wrapper.setProps({ liveNarration: '' })
    await wrapper.setProps({
      game: makeDetail({ state: 'active_action', round_number: 7 }),
      log: [...committedLog, { round: 6, gm_response: '一盏提灯在雾中亮起。' }],
    })
    await nextTick()
    const round6Section = wrapper.get('section[data-round="6"]')
    expect(round6Section.findAll('.df-chronicle-enter').length).toBeGreaterThan(0)

    // Step 4 (Player submits the EXACT SAME text in Round 7):
    // must render normally because opt.round_number (7) > lastLogRound (6)!
    await wrapper.setProps({
      optimisticAction: { user_id: 'u1', character_name: '艾琳', text: '我调查古钟', round_number: 7 },
    })
    await nextTick()
    expect(wrapper.text().split('我调查古钟').length - 1).toBe(2)

    wrapper.unmount()
  })

  it('suppresses late trailing dialogue story_update matching the just-committed round and emits clear-live', async () => {
    const storyR5: StorySequence = {
      version: 1,
      segments: [
        { id: 'seg-1', kind: 'dialogue', speaker_id: 'npc-1', speaker_name: '守钟人', text: '潮水已经退去。' },
      ],
    }
    const wrapper = mount(PlayChronicle, {
      props: {
        gameKey: 'demo|story|bot',
        game: makeDetail({ state: 'active_action', round_number: 6 }),
        log: [{ round: 5, gm_response: '守钟人：潮水已经退去。', story: storyR5 }],
        players: PLAYERS,
        gmTitle: 'DM',
        busy: false,
        liveStory: null,
      },
      global: { plugins: [createPinia(), i18n] },
    })
    await wrapper.setProps({ liveStory: storyR5 })
    await nextTick()
    expect(wrapper.text().split('潮水已经退去。').length - 1).toBe(1)
    expect(wrapper.emitted('clear-live')).toBeTruthy()
    wrapper.unmount()
  })

  it('never drops historical manual rolls from rounds older than 20-round view or 50-round API window to the bottom (P2-6)', () => {
    // Simulate server returning last 50 rounds (rounds 6..55) of a 55-round game
    const paginatedLog: LogEntry[] = Array.from({ length: 50 }, (_, i) => ({
      round: i + 6,
      gm_response: `第 ${i + 6} 轮剧情`,
    }))
    const wrapper = mount(PlayChronicle, {
      props: {
        gameKey: 'demo|long|bot',
        game: makeDetail({ round_number: 56 }),
        log: paginatedLog,
        players: PLAYERS,
        gmTitle: 'DM',
        manualRolls: [
          { id: 'roll-r1', round_number: 1, label: '早于分页窗口的检定', formula: '1d20', results: { u1: { total: 14 } } },
          { id: 'roll-r10', round_number: 10, label: '超出20轮折叠窗的检定', formula: '1d20', results: { u1: { total: 11 } } },
          { id: 'roll-active', round_number: 56, label: '当前自由骰', formula: '1d20', results: { u1: { total: 19 } } },
        ],
      },
      global: { plugins: [createPinia(), i18n] },
    })

    const cards = wrapper.findAll('[data-testid="manual-roll-timeline-card"]')
    expect(cards).toHaveLength(1)
    expect(cards[0]!.text()).toContain('当前自由骰')
    expect(wrapper.text()).not.toContain('早于分页窗口的检定')
    expect(wrapper.text()).not.toContain('超出20轮折叠窗的检定')
    wrapper.unmount()
  })

  it('preserves pending actions in steady-state ruleset milestone rounds where lastLogRound === activeRound (P1-2) and multiplayer same-text actions (P2-1)', () => {
    const milestoneLog: LogEntry[] = [
      {
        round: 6,
        actions: [{ user_id: 'system', text: '战斗结束' }],
        gm_response: '战斗结算完成。',
      },
    ]
    // Steady-state after ruleset milestone: detail.round_number === 6, log[-1].round === 6
    const steadyDetail = makeDetail({
      round_number: 6,
      state: 'active_action',
      multiplayer: {
        submitted_actions: [{ user_id: 'u2', character_name: '鲍勃', text: '观察四周' }],
      },
    })
    expect(logAdvancedAheadOfDetail(steadyDetail, milestoneLog)).toBe(false)

    // Both teammate's submitted action AND local player's same-text optimistic action MUST remain visible!
    const merged = mergePendingRoundActions(
      [{ user_id: 'u2', character_name: '鲍勃', text: '观察四周' }],
      { user_id: 'u1', character_name: '艾琳', text: '观察四周', round_number: 6 },
      milestoneLog,
      6,
      () => ['战斗结束'],
    )
    expect(merged).toHaveLength(2)
    expect(merged.map(a => a.user_id)).toEqual(['u2', 'u1'])

    // Teammate submitting identical text must NOT clear u1's optimistic action either
    expect(
      isOptimisticActionSubmitted(steadyDetail, { user_id: 'u1', text: '观察四周', round_number: 6 }),
    ).toBe(false)
    expect(
      isOptimisticActionSubmitted(steadyDetail, { user_id: 'u2', text: '观察四周', round_number: 6 }),
    ).toBe(true)
  })

  it('resolves activeRoundNumber accurately on fresh/reset round_number === 0 games (P2-3) and initializes cleanly on empty log (Nit 2)', async () => {
    expect(resolveActiveRoundNumber(makeDetail({ round_number: 0 }), [{ round: 0, gm_response: '开场' }])).toBe(1)
    expect(resolveActiveRoundNumber(makeDetail({ round_number: 0 }), [])).toBe(1)
    expect(resolveActiveRoundNumber(makeDetail({ round_number: 5 }), [{ round: 4, gm_response: 'R4' }])).toBe(5)

    // Empty initial log -> Round 1 commit should still trigger trailing suppression & fresh reveal
    const wrapper = mount(PlayChronicle, {
      props: {
        gameKey: 'demo|empty|bot',
        game: makeDetail({ round_number: 1, state: 'active_action' }),
        log: [],
        players: PLAYERS,
        gmTitle: 'DM',
        busy: false,
        liveNarration: '',
      },
      global: { plugins: [createPinia(), i18n] },
    })
    await wrapper.setProps({
      game: makeDetail({ round_number: 2, state: 'active_action' }),
      log: [{ round: 1, gm_response: '第一轮雾中启程。' }],
    })
    await nextTick()
    // Late trailing delta for Round 1 right after commit MUST emit clear-live
    await wrapper.setProps({ liveNarration: '第一轮雾中启程。' })
    await nextTick()
    expect(wrapper.emitted('clear-live')).toBeTruthy()
    wrapper.unmount()
  })

  it('prunes settledFromLiveRounds on rollback so replayed non-streamed round animates normally (Nit 1)', async () => {
    const wrapper = mount(PlayChronicle, {
      props: {
        gameKey: 'demo|rb|bot',
        game: makeDetail({ round_number: 2, state: 'active_judgment' }),
        log: [{ round: 1, gm_response: 'R1' }],
        players: PLAYERS,
        gmTitle: 'DM',
        busy: true,
        liveNarration: '实时流 R2',
      },
      global: { plugins: [createPinia(), i18n] },
    })
    await wrapper.setProps({
      game: makeDetail({ round_number: 3, state: 'active_action' }),
      log: [{ round: 1, gm_response: 'R1' }, { round: 2, gm_response: '实时流 R2' }],
      busy: false,
      liveNarration: '',
    })
    await nextTick()
    expect(wrapper.get('section[data-round="2"]').findAll('.df-chronicle-enter')).toHaveLength(0)

    // Roll back to Round 1, then commit Round 2 non-streamed
    await wrapper.setProps({
      game: makeDetail({ round_number: 2, state: 'active_action' }),
      log: [{ round: 1, gm_response: 'R1' }],
    })
    await nextTick()
    await wrapper.setProps({
      game: makeDetail({ round_number: 3, state: 'active_action' }),
      log: [{ round: 1, gm_response: 'R1' }, { round: 2, gm_response: '重打 R2' }],
    })
    await nextTick()
    expect(wrapper.get('section[data-round="2"]').findAll('.df-chronicle-enter').length).toBeGreaterThan(0)
    wrapper.unmount()
  })
})

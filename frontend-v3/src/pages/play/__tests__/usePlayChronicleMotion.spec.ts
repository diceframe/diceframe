import { defineComponent, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { CheckResult, GameDetail, LogEntry, StorySequence } from '@/api/types'
import {
  isSystemStartAction,
  normalizeChronicleActions,
  resolveActiveRoundChecks,
  usePlayChronicleMotion,
} from '../usePlayChronicleMotion'

function mountMotion(opts: Parameters<typeof usePlayChronicleMotion>[0]) {
  let api!: ReturnType<typeof usePlayChronicleMotion>
  const Host = defineComponent({
    setup() {
      api = usePlayChronicleMotion(opts)
      return {}
    },
    template: '<div />',
  })
  const wrapper = mount(Host)
  return { wrapper, api }
}

describe('usePlayChronicleMotion', () => {
  it('never replays dice animation when a check moves from activeChecks into committed log', async () => {
    const gameKey = ref<string | undefined>('g1')
    const log = ref<LogEntry[]>([
      { round: 1, gm_response: 'Opening', check_results: [{ check_id: 'chk-hist', roll: 12, label: 'History' }] },
    ])
    const activeChecks = ref<CheckResult[]>([])
    const activeRound = ref(2)
    const liveNarration = ref<string | undefined>('')
    const liveStory = ref<StorySequence | null | undefined>(null)

    const { wrapper, api } = mountMotion({
      gameKey,
      log,
      activeChecks,
      activeRound,
      liveNarration,
      liveStory,
      gmTextOf: entry => String(entry.gm_response || ''),
    })

    // Historical checks must NOT animate on initial load
    expect(api.isCheckAnimated({ check_id: 'chk-hist', roll: 12 }, 1, 0)).toBe(false)

    // New check arrives during ACTIVE_JUDGMENT -> animates ONCE in the live slot
    const liveChk: CheckResult = { check_id: 'chk-r2', roll: 18, label: 'Perception' }
    activeChecks.value = [liveChk]
    await nextTick()
    expect(api.isLiveCheckAnimated(liveChk, 0)).toBe(true)

    // Turn commits: live check clears and lands in log -> MUST NOT replay animation!
    activeChecks.value = []
    log.value = [
      ...log.value,
      { round: 2, gm_response: 'You spot a trap.', check_results: [liveChk] },
    ]
    await nextTick()
    expect(api.isCheckAnimated(liveChk, 2, 0)).toBe(false)

    // Non-live check landing directly in log -> animates once in log
    const directChk: CheckResult = { check_id: 'chk-r3', roll: 7, label: 'Stealth' }
    log.value = [
      ...log.value,
      { round: 3, gm_response: 'A twig snaps.', check_results: [directChk] },
    ]
    await nextTick()
    expect(api.isCheckAnimated(directChk, 3, 0)).toBe(true)

    wrapper.unmount()
  })

  it('deduplicates activeRoundChecks already present in committed log', () => {
    const chk: CheckResult = { check_id: 'chk-1', roll: 15, label: 'Athletics' }
    const game = {
      game_key: 'g1',
      round_check_results: [chk],
    } as GameDetail
    const committed: LogEntry[] = [{ round: 2, gm_response: 'Done', check_results: [chk] }]
    expect(resolveActiveRoundChecks(game, committed)).toEqual([])
    expect(resolveActiveRoundChecks(game, [])).toHaveLength(1)
  })

  it('does not re-trigger freshRevealRound on same-round refresh or after SSE live streaming', async () => {
    const gameKey = ref<string | undefined>('g1')
    const log = ref<LogEntry[]>([{ round: 1, gm_response: 'Start' }])
    const liveNarration = ref<string | undefined>('')
    const liveStory = ref<StorySequence | null | undefined>(null)

    const { wrapper, api } = mountMotion({
      gameKey,
      log,
      liveNarration,
      liveStory,
      gmTextOf: entry => String(entry.gm_response || ''),
    })

    // Simulate live streaming during round 2
    liveNarration.value = 'The door creaks open.'
    await nextTick()
    // Mid-turn same-round log refresh (length unchanged) must NOT clear hadLiveStreamInTurn
    log.value = [{ round: 1, gm_response: 'Start' }]
    await nextTick()
    expect(api.freshRevealRound.value).toBeNull()

    // Round 2 commits after live stream -> must NOT re-typewrite
    liveNarration.value = ''
    log.value = [{ round: 1, gm_response: 'Start' }, { round: 2, gm_response: 'The door creaks open.' }]
    await nextTick()
    expect(api.freshRevealRound.value).toBeNull()

    // Non-streamed round 3 commits -> triggers freshRevealRound once
    log.value = [...log.value, { round: 3, gm_response: 'Silence falls.' }]
    await nextTick()
    expect(api.freshRevealRound.value).toBe(3)

    wrapper.unmount()
  })

  it('filters the opening system action by structure instead of only zh/en labels', () => {
    expect(isSystemStartAction({ round: 0 }, 'system', 'ゲーム開始')).toBe(true)
    expect(isSystemStartAction({ round: 0 }, 'system', 'Spielbeginn')).toBe(true)
    expect(isSystemStartAction({ round: 0 }, 'system', 'anything')).toBe(true)
    expect(isSystemStartAction({ round: 2 }, 'system', 'Public announcement')).toBe(false)
    expect(isSystemStartAction({ round: 1 }, 'system', 'Game Start')).toBe(true)
    expect(isSystemStartAction({ round: 1 }, 'u1', 'Game Start')).toBe(false)

    const openingEntry: LogEntry = {
      round: 0,
      actions: [{ user_id: 'system', text: 'ゲーム開始' }],
    }
    expect(normalizeChronicleActions(openingEntry, undefined, 'Player')).toEqual([])

    const announcementEntry: LogEntry = {
      round: 2,
      actions: [
        { user_id: 'system', text: 'Public announcement' },
        { user_id: 'u1', character_name: 'Alice', text: 'Game Start' },
      ],
    }
    expect(normalizeChronicleActions(announcementEntry, undefined, 'Player')).toEqual([
      { uid: 'system', speaker: 'system', text: 'Public announcement' },
      { uid: 'u1', speaker: 'Alice', text: 'Game Start' },
    ])

    const legacyEntry: LogEntry = {
      round: 1,
      player_actions: { system: '游戏开始', u1: 'Hello' },
    }
    expect(normalizeChronicleActions(legacyEntry, undefined, 'Player')).toEqual([
      { uid: 'u1', speaker: 'u1', text: 'Hello' },
    ])
  })
})

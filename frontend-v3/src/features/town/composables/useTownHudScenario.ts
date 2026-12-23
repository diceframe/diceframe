import { computed } from 'vue'
import { useTownStore } from '../store'

export function useTownHudScenario() {
  const store = useTownStore()

  const werewolfState = computed(() =>
    store.activeTown?.scenarioKind === 'werewolf' ? (store.activeTown.werewolfGame ?? null) : null,
  )
  const werewolfAliveCount = computed(
    () => (werewolfState.value?.seats ?? []).filter((s) => s.alive).length,
  )
  const battleRoyaleState = computed(() =>
    store.activeTown?.scenarioKind === 'battle_royale' ? (store.activeTown.battleRoyale ?? null) : null,
  )
  const brAliveCount = computed(
    () => (battleRoyaleState.value?.survivors ?? []).filter((s) => s.alive).length,
  )
  const councilVoteState = computed(() =>
    store.activeTown?.scenarioKind === 'council_vote' ? (store.activeTown.councilVote ?? null) : null,
  )
  const relicHuntState = computed(() =>
    store.activeTown?.scenarioKind === 'relic_hunt' ? (store.activeTown.relicHunt ?? null) : null,
  )
  const isMysteryMode = computed(() => (store.activeTown?.scenarioKind || 'mystery') === 'mystery')
  const isSliceOfLifeMode = computed(() => store.activeTown?.scenarioKind === 'slice_of_life')
  const activeScenarioHud = computed(() => {
    const kind = store.activeTown?.scenarioKind || 'mystery'
    return store.copy.v4.scenarioHud[kind] ?? store.copy.v4.scenarioHud.mystery
  })

  const currentPhaseText = computed(() => {
    if (werewolfState.value) {
      return store.copy.v4.werewolfPhases[werewolfState.value.phase] || werewolfState.value.phase
    }
    if (battleRoyaleState.value) {
      return store.copy.v4.battleRoyaleTideLabel(
        battleRoyaleState.value.tideRing,
        battleRoyaleState.value.maxRings,
      )
    }
    if (councilVoteState.value) {
      return store.copy.v4.councilPhases[councilVoteState.value.phase] || councilVoteState.value.phase
    }
    if (relicHuntState.value) {
      return store.copy.v4.relicNames[relicHuntState.value.relicKey] || relicHuntState.value.relicKey
    }
    const sc = store.activeTown?.scenario
    if (!sc) return ''
    return sc.currentPhase || sc.phases?.[sc.phaseIndex ?? 0] || ''
  })

  const clues = computed(() => store.activeTown?.scenario?.clues ?? [])
  const fateClues = computed(() => store.activeTown?.fateSeed?.clues ?? [])
  const unlockedClueCount = computed(
    () =>
      clues.value.filter((c) => c.unlocked).length +
      fateClues.value.filter((c) => c.discovered).length,
  )
  const totalClueCount = computed(() => clues.value.length + fateClues.value.length)
  const doomClock = computed(() => store.activeTown?.doomClock ?? null)
  const hasEnding = computed(() => Boolean(store.activeTown?.endingState))

  return {
    werewolfState,
    werewolfAliveCount,
    battleRoyaleState,
    brAliveCount,
    councilVoteState,
    relicHuntState,
    isMysteryMode,
    isSliceOfLifeMode,
    activeScenarioHud,
    currentPhaseText,
    clues,
    fateClues,
    unlockedClueCount,
    totalClueCount,
    doomClock,
    hasEnding,
  }
}

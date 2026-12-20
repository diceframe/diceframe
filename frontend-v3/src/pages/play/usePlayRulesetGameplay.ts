import { computed, ref, watch, type Ref } from 'vue'
import { errorMessage } from '@/api/client'
import { rulesetGameplayApi, type GameplayResponse, type JsonRecord } from '@/api/modules/rulesetGameplay'
import { intentId } from '@/features/rulesets/dnd2024/combat/combatSupport'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatState,
  RulesetPendingDecision,
} from '@/features/rulesets/dnd2024/combat/types'
import type { RulesetGameplayScene } from '@/features/rulesets/SceneCard.vue'
import { useToastStore } from '@/stores/useToastStore'

/** Extract normalized pending decisions from available_actions or gameplay payload. */
export function extractPendingDecisions(res: GameplayResponse | null): RulesetPendingDecision[] {
  if (!res) return []
  const gp = (res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : res) as JsonRecord
  const rawActions = res.available_actions || gp.available_actions
  if (Array.isArray(rawActions)) {
    const resolveAction = (rawActions as RulesetCombatAction[]).find(a => a.type === 'decision.resolve')
    if (Array.isArray(resolveAction?.decisions) && resolveAction.decisions.length) {
      return resolveAction.decisions
    }
  }
  const combat = (gp.combat || res.combat) as RulesetCombatState | undefined
  const list = combat?.pending_decisions || gp.pending_decisions || res.pending_decisions
  return Array.isArray(list) ? (list as RulesetPendingDecision[]) : []
}

/** Extract active travel/wilderness open scene when present on server gameplay projection. */
export function extractOpenScene(res: GameplayResponse | null): RulesetGameplayScene | null {
  if (!res) return null
  const gp = (res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : res) as JsonRecord
  const s = gp.scene
  return s && typeof s === 'object' && 'occurrence_id' in s ? (s as unknown as RulesetGameplayScene) : null
}

export function usePlayRulesetGameplay(
  gameKey: Ref<string>,
  onRefresh: () => void | Promise<void>,
) {
  const toast = useToastStore()
  const gameplayRes = ref<GameplayResponse | null>(null)
  const combatSplitActive = ref(false)
  const combatFullscreen = ref(false)
  const rulesetBusy = ref(false)
  let epoch = 0

  const rulesetGameplay = computed<JsonRecord | null>(() => {
    const res = gameplayRes.value
    if (!res) return null
    const gp = (res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : res) as JsonRecord
    return gp
  })

  const combat = computed<RulesetCombatState | null>(() => {
    const c = rulesetGameplay.value?.combat || gameplayRes.value?.combat
    return c && typeof c === 'object' ? (c as RulesetCombatState) : null
  })

  const hasAuthoritativeCombat = computed(() => Boolean(combat.value))
  const combatActive = computed(() => String(combat.value?.status || '') === 'active')
  const combatStateVersion = computed(() => Number(rulesetGameplay.value?.state_version ?? 0))
  const combatActors = computed<RulesetCombatActor[]>(() => (
    Array.isArray(combat.value?.actors) ? combat.value.actors : []
  ))
  const pendingDecisions = computed<RulesetPendingDecision[]>(() => extractPendingDecisions(gameplayRes.value))
  const openScene = computed<RulesetGameplayScene | null>(() => extractOpenScene(gameplayRes.value))
  const encounterPending = computed(() => (
    (rulesetGameplay.value?.encounter_request as JsonRecord | undefined)?.status === 'pending'
  ))

  watch(combatActive, (active) => {
    if (!active) {
      combatSplitActive.value = false
      combatFullscreen.value = false
    }
  })

  watch(gameKey, () => {
    epoch += 1
    gameplayRes.value = null
    combatSplitActive.value = false
    combatFullscreen.value = false
  })

  function openCombatFullscreen(): void {
    if (!combatActive.value) return
    combatSplitActive.value = true
    combatFullscreen.value = true
  }

  function toggleCombatFullscreen(): void {
    if (!combatActive.value) return
    combatFullscreen.value = !combatFullscreen.value
    if (combatFullscreen.value) combatSplitActive.value = true
  }

  function closeCombatStage(): void {
    combatFullscreen.value = false
    combatSplitActive.value = false
  }

  async function loadGameplay(explicitKey?: string): Promise<void> {
    const target = explicitKey || gameKey.value
    if (!target) {
      gameplayRes.value = null
      return
    }
    const seq = ++epoch
    try {
      const res = await rulesetGameplayApi.availableActions(target)
      if (seq !== epoch || gameKey.value !== target) return
      gameplayRes.value = res
    } catch {
      if (seq === epoch) gameplayRes.value = null
    }
  }

  function applyGameplayPayload(gp: JsonRecord | null): void {
    if (!gp) {
      gameplayRes.value = null
      return
    }
    gameplayRes.value = {
      ...(gameplayRes.value || {}),
      gameplay: gp,
    }
  }

  async function submitRulesetIntent(payload: JsonRecord): Promise<void> {
    const target = gameKey.value
    if (!target || rulesetBusy.value) return
    rulesetBusy.value = true
    try {
      const res = await rulesetGameplayApi.submitIntent(target, {
        intent_id: intentId(),
        expected_version: combatStateVersion.value,
        ...payload,
      })
      if (res?.ok === false) {
        toast.error(String(res.error || 'Intent rejected'))
        return
      }
      gameplayRes.value = res
      await onRefresh()
    } catch (err) {
      toast.error(errorMessage(err))
      await loadGameplay(target)
    } finally {
      rulesetBusy.value = false
    }
  }

  async function resolveCombatDecision(
    dec: RulesetPendingDecision,
    option: string,
    extra: JsonRecord = {},
  ): Promise<void> {
    const target = gameKey.value
    const decisionId = String(dec.decision_id || dec.id || '')
    if (!target || !decisionId || rulesetBusy.value) return
    rulesetBusy.value = true
    try {
      const res = await rulesetGameplayApi.resolveDecision(target, decisionId, {
        type: 'decision.resolve',
        decision_id: decisionId,
        intent_id: intentId(),
        expected_version: combatStateVersion.value,
        option,
        ...extra,
      })
      gameplayRes.value = res
      await onRefresh()
    } catch (err) {
      toast.error(errorMessage(err))
      await loadGameplay(target)
    } finally {
      rulesetBusy.value = false
    }
  }

  return {
    gameplayRes,
    rulesetGameplay,
    combatSplitActive,
    combatFullscreen,
    openCombatFullscreen,
    toggleCombatFullscreen,
    closeCombatStage,
    rulesetBusy,
    hasAuthoritativeCombat,
    combatActive,
    combatStateVersion,
    combatActors,
    pendingDecisions,
    openScene,
    encounterPending,
    loadGameplay,
    applyGameplayPayload,
    submitRulesetIntent,
    resolveCombatDecision,
  }
}

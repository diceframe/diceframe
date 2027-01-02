import { computed, ref, watch, type Ref } from 'vue'
import { errorMessage } from '@/api/client'
import { rulesetGameplayApi, type GameplayResponse, type JsonRecord } from '@/api/modules/rulesetGameplay'
import { intentId } from '@/lib/intentId'
import { classifyTurnSubmitFailure, turnIdempotencyKey, withRefetchedTurnReceipt } from '@/features/rulesets/turnRetry'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatState,
  RulesetGameplayScene,
  RulesetPendingDecision,
} from '@/features/rulesets/contracts/playContract'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const GAMEPLAY_RESPONSE_META_KEYS = ['ok', 'game_key', 'rule_id', 'ruleset_runtime', 'version'] as const
const GAMEPLAY_DERIVED_TOP_LEVEL_KEYS = [
  'available_actions',
  'panels',
  'pending_decisions',
  'combat',
  'combat_transcript',
  'recent_combat_events',
  'campaign',
  'encounter',
  'result',
] as const

/**
 * Build the next gameplay response from a fresh gameplay projection.
 *
 * Metadata from the previous response is kept, but top-level derived fields
 * (available_actions, pending_decisions, combat, ...) are never inherited:
 * keeping them would let stale decisions shadow and flash against the new
 * gameplay payload. Fresh copies carried by the payload itself are mirrored.
 */
export function replaceGameplayPayload(
  previous: GameplayResponse | null,
  gp: JsonRecord | null,
): GameplayResponse | null {
  if (!gp) return null
  const next: GameplayResponse = { gameplay: gp }
  const nextRecord = next as JsonRecord
  if (previous) {
    const previousRecord = previous as JsonRecord
    for (const key of GAMEPLAY_RESPONSE_META_KEYS) {
      if (previousRecord[key] !== undefined) nextRecord[key] = previousRecord[key]
    }
  }
  for (const key of GAMEPLAY_DERIVED_TOP_LEVEL_KEYS) {
    if (gp[key] !== undefined) nextRecord[key] = gp[key]
  }
  return next
}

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

export interface RulesetSubmitResult {
  ok: boolean
  code?: string
  message?: string
}

/** True only when the server-declared game detail exposes a ruleset runtime supporting authoritative intents. */
export function supportsAuthoritativeIntents(
  game: { ruleset_runtime?: Record<string, unknown> } | null | undefined,
): boolean {
  if (!game) return false
  const runtime = game.ruleset_runtime
  if (!runtime || typeof runtime !== 'object') return false
  const caps = (runtime as { capabilities?: unknown }).capabilities
  if (!caps || typeof caps !== 'object') return true
  return Boolean((caps as Record<string, unknown>).authoritative_intents)
}

export function usePlayRulesetGameplay(
  gameKey: Ref<string>,
  onRefresh: () => void | Promise<void>,
  options?: { supportsIntents?: Ref<boolean> },
) {
  const toast = useToastStore()
  const { t } = useAppLocale()
  const gameplayRes = ref<GameplayResponse | null>(null)
  const combatSplitActive = ref(false)
  const combatFullscreen = ref(false)
  const rulesetBusy = ref(false)
  let gameGeneration = 0
  let loadSeq = 0
  let mutationSeq = 0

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

  // Server-declared runtime identity from the gameplay projection (`ruleset_runtime.id`).
  const rulesetRuntimeId = computed(() => {
    const runtime = gameplayRes.value?.ruleset_runtime as { id?: string } | undefined
    return runtime?.id ? String(runtime.id) : ''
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
    gameGeneration += 1
    gameplayRes.value = null
    combatSplitActive.value = false
    combatFullscreen.value = false
    rulesetBusy.value = false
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
    if (!target || (options?.supportsIntents && !options.supportsIntents.value)) {
      gameplayRes.value = null
      return
    }
    const gen = gameGeneration
    const seq = ++loadSeq
    try {
      const res = await rulesetGameplayApi.availableActions(target)
      if (gen !== gameGeneration || seq !== loadSeq || gameKey.value !== target) return
      gameplayRes.value = res
    } catch {
      if (gen === gameGeneration && seq === loadSeq && gameKey.value === target) gameplayRes.value = null
    }
  }

  function applyGameplayPayload(gp: JsonRecord | null): void {
    gameplayRes.value = replaceGameplayPayload(gameplayRes.value, gp)
  }

  async function runIntent(payload: JsonRecord): Promise<RulesetSubmitResult> {
    const target = gameKey.value
    if (!target || rulesetBusy.value) return { ok: false, message: t('requestFailed') }
    const gen = gameGeneration
    const seq = ++mutationSeq
    const isTurnSession = typeof payload.session_id === 'string' && Boolean(payload.session_id)
    const body: JsonRecord = {
      intent_id: intentId(),
      expected_version: combatStateVersion.value,
      ...payload,
    }
    if (isTurnSession && (typeof body.idempotency_key !== 'string' || !body.idempotency_key)) {
      body.idempotency_key = turnIdempotencyKey()
    }
    rulesetBusy.value = true
    try {
      let res: GameplayResponse
      try {
        res = await rulesetGameplayApi.submitIntent(target, body)
      } catch (firstErr) {
        // C06 L-4/V27: only transport/timeout/5xx/409 failures may safely re-fetch
        // the original receipt by the exact same operation key; 4xx rejections
        // require human re-decision and must not blind-retry a write.
        const stale = gen !== gameGeneration || target !== gameKey.value || seq !== mutationSeq
        if (stale || !isTurnSession || classifyTurnSubmitFailure(firstErr) !== 'refetch_receipt') throw firstErr
        try {
          const retryRes = await rulesetGameplayApi.submitIntent(target, body)
          if (retryRes?.ok === false) throw Object.assign(new Error(String(retryRes.error || t('requestFailed'))), { code: retryRes.code })
          res = retryRes
        } catch (refetchErr) {
          const errToReport = refetchErr
          if (gen !== gameGeneration || target !== gameKey.value || seq !== mutationSeq) return { ok: false }
          const message = errorMessage(errToReport)
          toast.error(message)
          await loadGameplay(target)
          return { ok: false, message }
        }
      }
      if (gen !== gameGeneration || target !== gameKey.value || seq !== mutationSeq) return { ok: false }
      if (res?.ok === false) {
        const message = String(res.error || t('requestFailed'))
        toast.error(message)
        return { ok: false, code: res.code, message }
      }
      // Invalidate any load that started before this mutation response; it must not
      // overwrite the authoritative mutation result when it resolves later.
      loadSeq += 1
      gameplayRes.value = isTurnSession ? withRefetchedTurnReceipt(res) : res
      await onRefresh()
      return { ok: true }
    } catch (err) {
      if (gen !== gameGeneration || target !== gameKey.value || seq !== mutationSeq) return { ok: false }
      const message = errorMessage(err)
      toast.error(message)
      await loadGameplay(target)
      return { ok: false, message }
    } finally {
      if (gen === gameGeneration && seq === mutationSeq) rulesetBusy.value = false
    }
  }

  async function submitRulesetIntent(payload: JsonRecord): Promise<void> {
    await runIntent(payload)
  }

  /** Send a combat chat message through the shared gameplay intent pipeline. */
  async function submitCombatMessage(text: string): Promise<RulesetSubmitResult> {
    return runIntent({ type: 'combat.message', text })
  }

  async function resolveCombatDecision(
    dec: RulesetPendingDecision,
    option: string,
    extra: JsonRecord = {},
  ): Promise<void> {
    const target = gameKey.value
    const decisionId = String(dec.decision_id || dec.id || '')
    if (!target || !decisionId || rulesetBusy.value) return
    const gen = gameGeneration
    const seq = ++mutationSeq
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
      if (gen !== gameGeneration || target !== gameKey.value || seq !== mutationSeq) return
      if (res?.ok === false) {
        toast.error(String(res.error || t('requestFailed')))
        await loadGameplay(target)
        return
      }
      loadSeq += 1
      gameplayRes.value = res
      await onRefresh()
    } catch (err) {
      if (gen !== gameGeneration || target !== gameKey.value || seq !== mutationSeq) return
      toast.error(errorMessage(err))
      await loadGameplay(target)
    } finally {
      if (gen === gameGeneration && seq === mutationSeq) rulesetBusy.value = false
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
    rulesetRuntimeId,
    combatActors,
    pendingDecisions,
    openScene,
    encounterPending,
    loadGameplay,
    applyGameplayPayload,
    submitRulesetIntent,
    submitCombatMessage,
    resolveCombatDecision,
  }
}

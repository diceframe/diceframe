import type { Ref } from 'vue'
import { gamesApi } from '@/api/endpoints'
import { ApiError, errorMessage } from '@/api/client'
import type { CheckResult, PlayerSeat } from '@/api/types'
import type { PlayViewerQuery } from '@/api/modules/games'
import type { GameRefreshScope } from '@/composables/gameSse'
import type { JsonRecord } from '@/features/rulesets/api'
import { sampleGestureEntropy } from '@/lib/gestureEntropy'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import type { ActionSubmitResult } from './PlayComposer.vue'

export interface OptimisticPlayAction {
  user_id: string
  character_name: string
  text: string
  round_number?: number
}

export interface PlayActionsDeps {
  gameKey: Ref<string>
  activeRoundNumber: Readonly<Ref<number>>
  players: Ref<PlayerSeat[]>
  activeUserId: Ref<string>
  viewerQuery: Readonly<Ref<PlayViewerQuery>>
  submitting: Ref<boolean>
  optimisticAction: Ref<OptimisticPlayAction | null>
  isGm: Readonly<Ref<boolean>>
  rulesetBusy: Readonly<Ref<boolean>>
  clearLiveNarration: () => void
  loadGame: (scope?: GameRefreshScope[]) => Promise<void>
  submitRulesetIntent: (payload: JsonRecord) => Promise<void>
}

/**
 * Player action submission plus GM command wrappers for the main play page.
 * Keeps optimistic state, busy toggles, and toast/error handling identical to
 * the original inline handlers.
 */
export function usePlayActions(deps: PlayActionsDeps) {
  const { t } = useAppLocale()
  const toast = useToastStore()
  const { gameKey, activeRoundNumber, players, activeUserId, viewerQuery, submitting, optimisticAction, isGm, rulesetBusy, clearLiveNarration, loadGame, submitRulesetIntent } = deps

  async function submitAction(text: string, selectedSkill?: string): Promise<ActionSubmitResult> {
    if (!gameKey.value) return { ok: false, message: t('requestFailed') }
    const curPlayer = players.value.find(p => p.user_id === activeUserId.value) || players.value[0]
    clearLiveNarration()
    optimisticAction.value = {
      user_id: activeUserId.value || curPlayer?.user_id || '',
      character_name: String(curPlayer?.character_name || curPlayer?.name || t('player')),
      text,
      round_number: activeRoundNumber.value,
    }
    submitting.value = true
    try {
      const ent = sampleGestureEntropy()
      await gamesApi.submitAction(gameKey.value, {
        action: text,
        text,
        ...(activeUserId.value ? { user_id: activeUserId.value } : {}),
        ...(selectedSkill ? { selected_skill: selectedSkill } : {}),
        ...(ent ? { entropy: ent.entropy, entropy_source: ent.entropySource } : {}),
      }, viewerQuery.value)
      await loadGame(['detail', 'players', 'log'])
      return { ok: true }
    } catch (err) {
      optimisticAction.value = null
      const msg = errorMessage(err)
      toast.error(msg)
      if (!(err instanceof ApiError) || [409, 500, 502].includes(err.status)) {
        void loadGame(['detail'])
      }
      return { ok: false, code: err instanceof ApiError ? err.code : undefined, message: msg }
    } finally {
      submitting.value = false
    }
  }

  async function runGmAction(fn: () => Promise<unknown>, successKey?: string) {
    if (!gameKey.value) return
    submitting.value = true
    try {
      const res = await fn()
      if (res && typeof res === 'object') {
        const rec = res as Record<string, unknown>
        if (rec.ok === false || ('narration' in rec && rec.narration === null)) {
          const msg = String(rec.error || (typeof rec.narration === 'string' && rec.narration.trim() ? rec.narration : '') || t('requestFailed'))
          toast.error(msg)
          return
        }
      }
      await loadGame()
      if (successKey) toast.success(t(successKey))
    } catch (err) {
      toast.error(errorMessage(err))
      if (!(err instanceof ApiError) || [409, 500, 502].includes(err.status)) {
        void loadGame(['detail'])
      }
    } finally {
      submitting.value = false
    }
  }

  async function handleRollbackRound() {
    if (!isGm.value || !gameKey.value) return
    const ok = await toast.confirm({ title: t('rollbackRound'), content: t('rollbackRound'), confirmText: t('confirm'), danger: true })
    if (!ok) return
    clearLiveNarration()
    await runGmAction(() => gamesApi.rollback(gameKey.value))
  }

  async function handleForceAdvance() {
    if (!isGm.value || !gameKey.value) return
    clearLiveNarration()
    await runGmAction(() => gamesApi.advance(gameKey.value, true))
  }

  async function handleEndCombat() {
    if (!isGm.value || rulesetBusy.value) return
    const ok = await toast.confirm({ title: t('combatEndBattle'), content: t('combatEndBattle'), confirmText: t('confirm'), danger: true })
    if (ok) await submitRulesetIntent({ type: 'combat.end' })
  }

  async function handleLuckDecision(check: CheckResult, spend: boolean) {
    if (!gameKey.value || !check.check_id) return
    await runGmAction(() => gamesApi.checkLuck(gameKey.value, String(check.check_id), spend))
  }

  return {
    submitAction,
    runGmAction,
    handleRollbackRound,
    handleForceAdvance,
    handleEndCombat,
    handleLuckDecision,
  }
}

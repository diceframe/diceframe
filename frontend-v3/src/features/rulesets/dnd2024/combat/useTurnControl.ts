import { computed, ref, watch } from 'vue'
import {
  rulesetGameplayApi,
  type GameplayResponse,
  type TurnControlCommandAction,
} from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

function responseVersion(res: GameplayResponse | null | undefined): number {
  if (!res) return 0
  const gp = res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : null
  return Number(gp?.state_version ?? res.version ?? 0)
}

export function useTurnControl(options: {
  gameKey: () => string
  gameplayRes: () => GameplayResponse | null
}) {
  const { t } = useAppLocale()
  const toast = useToastStore()
  const controlBusy = ref(false)
  const gameplayOverride = ref<GameplayResponse | null>(null)
  const overrideVersion = ref(0)
  let overrideKey = options.gameKey()

  watch(() => options.gameKey(), key => {
    if (key !== overrideKey) {
      overrideKey = key
      gameplayOverride.value = null
    }
  })

  watch(() => options.gameplayRes(), (res) => {
    if (!gameplayOverride.value || !res) return
    if (responseVersion(res) >= overrideVersion.value) {
      gameplayOverride.value = null
    }
  })

  const effectiveGameplayRes = computed<GameplayResponse | null>(() => (
    gameplayOverride.value ?? options.gameplayRes()
  ))

  async function runControlCommand(action: TurnControlCommandAction, actorRef?: string): Promise<boolean> {
    if (controlBusy.value) return false
    controlBusy.value = true
    try {
      const res = await rulesetGameplayApi.submitTurnControl(options.gameKey(), {
        action,
        ...(actorRef ? { actor_ref: actorRef } : {}),
      })
      if (!res || res.ok === false) {
        toast.error(String(res?.error || t('turnControlFailed')))
        return false
      }
      overrideVersion.value = responseVersion(res)
      gameplayOverride.value = res
      return true
    } catch (err) {
      const message = err instanceof Error && err.message ? err.message : t('turnControlFailed')
      toast.error(message)
      return false
    } finally {
      controlBusy.value = false
    }
  }

  return { controlBusy, gameplayOverride, effectiveGameplayRes, runControlCommand }
}

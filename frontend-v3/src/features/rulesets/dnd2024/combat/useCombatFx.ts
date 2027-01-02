import { onBeforeUnmount, ref } from 'vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { combatFxFromEvents, combatFxLifetimeMs, type CombatFxItem } from './combatFx'

/**
 * Holds transient board VFX cues for the latest resolved combat events and
 * cleans up timers on unmount.
 */
export function useCombatFx() {
  const fxItems = ref<CombatFxItem[]>([])
  let batch = 0
  let timer: ReturnType<typeof setTimeout> | undefined

  function clear(): void {
    if (timer) clearTimeout(timer)
    timer = undefined
    fxItems.value = []
  }

  function play(events: JsonRecord[], fallbackActorId: string): void {
    clear()
    const next = combatFxFromEvents(events, fallbackActorId, ++batch)
    if (!next.length) return
    fxItems.value = next
    timer = setTimeout(clear, combatFxLifetimeMs(next))
  }

  onBeforeUnmount(clear)
  return { fxItems, play, clear }
}

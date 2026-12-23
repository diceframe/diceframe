import { ref, shallowRef } from 'vue'
import type { NearbyInteractable, TownSaveData, TownUiTheme } from '../types'
import {
  loadOnboardingDismissed,
  loadUiScale,
  loadUiTheme,
  saveOnboardingDismissed,
  saveUiScale,
  saveUiTheme,
} from './persistence'

export interface UiControlsDeps {
  activeTown: () => TownSaveData | null
  inspectedNpcId: { value: string | null }
}

export function createUiControls(deps: UiControlsDeps) {
  const uiTheme = ref<TownUiTheme>(loadUiTheme())
  const onboardingDismissed = ref<boolean>(loadOnboardingDismissed())
  const uiScale = ref<number>(loadUiScale())
  const diceCheckOpen = ref(false)
  const diceCheckTarget = ref<{ targetType: 'npc' | 'object' | 'scene'; targetId: string; name: string }>({
    targetType: 'scene',
    targetId: 'town_square',
    name: '',
  })
  const nearbyInteractable = shallowRef<NearbyInteractable | null>(null)

  function setUiTheme(next: TownUiTheme) {
    uiTheme.value = next
    saveUiTheme(next)
  }

  function dismissOnboarding() {
    onboardingDismissed.value = true
    saveOnboardingDismissed()
  }

  function setUiScale(next: number) {
    const clamped = Math.round(Math.max(0.75, Math.min(1.35, next)) * 100) / 100
    uiScale.value = clamped
    saveUiScale(clamped)
  }

  function openDiceCheck(target?: { targetType: 'npc' | 'object' | 'scene'; targetId: string; name: string }) {
    const town = deps.activeTown()
    if (target) {
      diceCheckTarget.value = target
    } else if (nearbyInteractable.value) {
      diceCheckTarget.value = {
        targetType: nearbyInteractable.value.targetType,
        targetId: nearbyInteractable.value.targetId,
        name: nearbyInteractable.value.name,
      }
    } else if (deps.inspectedNpcId.value && town) {
      const inspectedId = deps.inspectedNpcId.value
      const npc = town.npcs.find((n) => n.id === inspectedId)
      diceCheckTarget.value = {
        targetType: 'npc',
        targetId: inspectedId,
        name: npc?.name || inspectedId,
      }
    } else {
      diceCheckTarget.value = {
        targetType: 'scene',
        targetId: 'town_square',
        name: town?.name || '',
      }
    }
    diceCheckOpen.value = true
  }

  return {
    uiTheme,
    setUiTheme,
    onboardingDismissed,
    dismissOnboarding,
    diceCheckOpen,
    diceCheckTarget,
    openDiceCheck,
    nearbyInteractable,
    uiScale,
    setUiScale,
  }
}

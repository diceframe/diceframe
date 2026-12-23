import { ref } from 'vue'
import { useTownStore } from '../store'

export function useTownHudScenarioActions() {
  const store = useTownStore()
  const scenarioActionBusy = ref(false)
  const wwTargetId = ref('')

  async function stepWerewolf(action: 'next_phase' | 'toggle_hide' | 'reset') {
    if (scenarioActionBusy.value) return
    scenarioActionBusy.value = true
    try {
      await store.runWerewolfAction({
        action,
        targetNpcId: action === 'next_phase' ? wwTargetId.value : '',
      })
    } finally {
      scenarioActionBusy.value = false
    }
  }

  async function stepBattleRoyale(action: 'advance_ring' | 'reset') {
    if (scenarioActionBusy.value) return
    scenarioActionBusy.value = true
    try {
      await store.runBattleRoyaleAction({ action })
    } finally {
      scenarioActionBusy.value = false
    }
  }

  return { scenarioActionBusy, wwTargetId, stepWerewolf, stepBattleRoyale }
}

import { computed, ref, type Ref } from 'vue'
import { errorMessage } from '@/api/client'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { rulesetGameplayApi } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import type { DraftEnemy } from './EncounterEnemyEditorModal.vue'
import { buildDraftEnemies, expandDraftEnemies } from './encounterDraftHelper'
import { prepareAiEncounterScene } from './encounterSceneSetup'

export interface EncounterAiProposalOptions {
  gameKey: () => string
  useGridCombat: Ref<boolean>
  mapBusy?: Ref<boolean>
  players: Ref<Array<{ uid: string; name: string }>>
  companions: Ref<Array<{ id: string; name: string }>>
  ensureRoster: () => Promise<boolean>
  attachSurprise: (payload: JsonRecord) => boolean
  resetSurprise: () => void
  submit: (payload: JsonRecord) => void
}

export function useEncounterAiProposal(options: EncounterAiProposalOptions) {
  const { t } = useAppLocale()
  const toast = useToastStore()
  const settingsStore = useSettingsStore()
  const aiProposal = ref<JsonRecord | null>(null)
  const aiDraft = ref<DraftEnemy[]>([])
  const aiBusy = ref(false)
  const aiSceneBusy = ref(false)
  const aiError = ref('')

  const aiSummary = computed(() => {
    const map = new Map<string, number>()
    for (const enemy of aiDraft.value) {
      if (!enemy.selected) continue
      const key = enemy.name.trim() || '?'
      map.set(key, (map.get(key) || 0) + Math.max(1, Math.floor(Number(enemy.quantity) || 1)))
    }
    return [...map].map(([name, quantity]) => ({ name, quantity }))
  })

  async function planAiEncounter(): Promise<void> {
    if (!options.gameKey() || aiBusy.value) return
    aiBusy.value = true
    aiError.value = ''
    try {
      const res = await rulesetGameplayApi.planTemporaryEncounter(options.gameKey())
      const encounter = (res.encounter && typeof res.encounter === 'object' ? res.encounter : null) as JsonRecord | null
      if (encounter) {
        aiProposal.value = encounter
        aiDraft.value = buildDraftEnemies(encounter)
      } else {
        aiError.value = String(res.error || t('encounterAiFailed'))
      }
    } catch (err) {
      aiError.value = errorMessage(err)
    } finally {
      aiBusy.value = false
    }
  }

  async function confirmAiEncounter(): Promise<void> {
    if (aiSceneBusy.value || options.mapBusy?.value) return
    const enemies = expandDraftEnemies(aiDraft.value)
    if (!enemies.length) return
    const payload: JsonRecord = {
      type: 'combat.start',
      mode: 'sandbox',
      temporary_encounter: true,
      enemies,
    }
    if (!options.attachSurprise(payload)) return
    let gridOpts: JsonRecord = {}
    if (options.useGridCombat.value) {
      aiSceneBusy.value = true
      try {
        if (!options.players.value.length) {
          const loaded = await options.ensureRoster()
          if (!loaded || !options.players.value.length) throw new Error('roster unavailable')
        }
        await prepareAiEncounterScene({
          gameKey: options.gameKey(),
          title: String(aiProposal.value?.title || ''),
          description: String(aiProposal.value?.description || ''),
          players: options.players.value.map(player => ({ uid: player.uid, name: player.name })),
          companions: options.companions.value,
          enemies: enemies.map(enemy => ({
            id: String(enemy.id || ''),
            name: String(enemy.name || enemy.id || ''),
            ...(typeof enemy.size === 'string' && enemy.size ? { size: enemy.size } : {}),
            hp: Number(enemy.hp) || 0,
            maxHp: Number(enemy.hp) || 0,
          })),
          withBackground: Boolean(settingsStore.config.imagegen_enabled),
        })
        gridOpts = { position_mode: 'grid' }
      } catch {
        toast.warning(t('encounterAiSceneFallback'))
        gridOpts = {}
      } finally {
        aiSceneBusy.value = false
      }
    }
    options.submit({ ...payload, ...gridOpts })
    aiProposal.value = null
    aiDraft.value = []
    options.resetSurprise()
  }

  return { aiProposal, aiDraft, aiBusy, aiSceneBusy, aiError, aiSummary, planAiEncounter, confirmAiEncounter }
}

import { watch } from 'vue'
import { useRoute } from 'vue-router'
import { catalogApi, charactersApi, generationApi, lorebookApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { LorebookCard, WorldSummary } from '@/api/types'
import { canonicalHasCompatibleRule, extractGeneratedWorldResult } from '@/features/create/createDraftStorage'
import { GAL_RULE_ID, galLinkageForActiveRule } from '@/features/create/galMode'
import { launchTargetFromQuery } from '@/features/create/adventureSelection'
import type { RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import type { LaunchMode } from './CreateStep1World.vue'
import type { CreateWizardState } from './useCreateWizardState'

export function resolveCreateRuleFromQuery(
  query: Record<string, unknown>,
  rules: Array<{ rule_id: string }>,
): { ruleId: string; isGal: boolean } | null {
  const mode = typeof query.mode === 'string' ? query.mode.trim().toLowerCase() : ''
  const rawRule = typeof query.rule === 'string' ? query.rule.trim() : ''
  if (mode === 'gal' || rawRule.toLowerCase() === 'gal' || rawRule === GAL_RULE_ID) {
    const hasGal = rules.some(r => r.rule_id === GAL_RULE_ID)
    return hasGal ? { ruleId: GAL_RULE_ID, isGal: true } : null
  }
  if (rawRule && rules.some(r => r.rule_id === rawRule)) {
    return { ruleId: rawRule, isGal: rawRule === GAL_RULE_ID }
  }
  return null
}

export interface CreateCatalogHooks {
  discoverRuleBuilderCached: (ruleId: string, language: string) => Promise<RuleBuilderDiscovery>
  loadWorldLorebooksCached: (worldId: string) => Promise<LorebookCard[]>
  invalidateWorldLorebooks: (worldId?: string) => void
  applyGameDefaultsFromSettings: () => void
  /** Run programmatic auto-fill without turning it into a user edit. */
  autoFill?: <T>(apply: () => T) => T
}

export function useCreateCatalog(state: CreateWizardState, hooks: CreateCatalogHooks) {
  const route = useRoute()
  const { t } = useAppLocale()
  const toast = useToastStore()
  const settingsStore = useSettingsStore()
  const autoFill = <T>(apply: () => T): T => (hooks.autoFill ? hooks.autoFill(apply) : apply())
  let ruleBuilderSeq = 0
  let lastSyncedRuleId = ''
  let languageLoadSeq = 0
  let optionsLoadSeq = 0

  async function syncRuleBuilder() {
    const ruleId = state.selectedRuleId.value
    const language = state.gameLanguage.value
    const requestSeq = ++ruleBuilderSeq
    if (!ruleId) {
      state.ruleBuilder.value = { supported: false, quickPresets: [], genericChoices: null }
      return
    }
    const discovery = await hooks.discoverRuleBuilderCached(ruleId, language)
    // A slower response for a rule/language the user already left must not
    // replace the current rule's presets or reset the party.
    if (
      requestSeq !== ruleBuilderSeq
      || state.selectedRuleId.value !== ruleId
      || state.gameLanguage.value !== language
    ) return
    const ruleChanged = ruleId !== lastSyncedRuleId
    lastSyncedRuleId = ruleId
    state.ruleBuilder.value = discovery
    const validPresetIds = new Set(discovery.quickPresets.map(p => p.id))
    const defaultPreset = !discovery.genericChoices ? discovery.quickPresets[0]?.id : undefined
    autoFill(() => {
      for (const seat of state.party.value) {
        if (seat.preset_id && !validPresetIds.has(seat.preset_id)) seat.preset_id = undefined
        if (ruleChanged && seat.card_id) seat.conversionDecision = undefined
        if (defaultPreset && !seat.card_id && !seat.preset_id && !canonicalHasCompatibleRule(seat.ruleset_character, ruleId)) {
          seat.preset_id = defaultPreset
        }
      }
    })
  }

  async function loadWorldLorebooks(worldId: string) {
    if (!worldId) { state.worldLorebooks.value = []; return }
    try {
      const list = await hooks.loadWorldLorebooksCached(worldId)
      if (state.activeWorldId.value === worldId) state.worldLorebooks.value = list
    } catch {
      if (state.activeWorldId.value === worldId) state.worldLorebooks.value = []
    }
  }

  async function loadAllLorebooks() {
    try { const res = await lorebookApi.books(undefined, true); state.allLorebooks.value = res.books || res.lorebooks || [] } catch { state.allLorebooks.value = [] }
  }

  function switchLaunchMode(next: LaunchMode) {
    state.launchMode.value = next
    if (next === 'seed') { state.step.value = 1; return }
    const targetWorldId = next === 'adventure'
      ? (state.adventureWorldId.value || (state.recommendedWorldInstalled.value ? state.recommendedWorldId.value : ''))
      : next === 'custom'
        ? state.generatedWorldId.value
        : state.selectedWorldId.value
    state.lorebookPolicy.value = targetWorldId ? 'world_default' : 'blank'
    state.excludedDefaultLorebookIds.value = []
    if (targetWorldId) void loadWorldLorebooks(targetWorldId)
    else if (!state.allLorebooks.value.length) void loadAllLorebooks()
  }

  function selectWorldTemplate(w: WorldSummary) {
    const id = state.worldIdOf(w)
    const rec = w as Record<string, unknown>
    state.selectedWorldId.value = id
    state.templateWorldName.value = String(w.name || w.world_name || id)
    state.templateWorldDesc.value = String(w.description || '')
    state.lorebookPolicy.value = 'world_default'
    state.selectedLorebookIds.value = []
    state.excludedDefaultLorebookIds.value = []
    const defRule = String(rec.default_rule || rec.recommended_rule || rec.rule_id || rec.default_rule_id || '')
    if (defRule && state.rules.value.some(r => r.rule_id === defRule)) state.selectedRuleId.value = defRule
  }

  async function handleSelectAdventure(key: string) {
    state.adventureWorldId.value = ''
    await state.adventureSelection.selectAdventure(key, state.rules.value)
    const adv = state.selectedAdventure.value
    if (adv) {
      state.adventureWorldName.value = String(adv.title || adv.name || adv.adventure_id)
      state.adventureWorldDesc.value = String(adv.opening_prompt || adv.summary || adv.description || '')
      const boundWorld = state.adventureWorldId.value || (state.recommendedWorldInstalled.value ? state.recommendedWorldId.value : '')
      state.excludedDefaultLorebookIds.value = []
      if (boundWorld) {
        state.lorebookPolicy.value = 'world_default'
        void loadWorldLorebooks(boundWorld)
      } else {
        state.lorebookPolicy.value = 'blank'
        state.worldLorebooks.value = []
      }
    }
  }

  function toggleLorebook(id: string) {
    state.selectedLorebookIds.value = state.selectedLorebookIds.value.includes(id) ? state.selectedLorebookIds.value.filter(x => x !== id) : [...state.selectedLorebookIds.value, id]
  }

  function excludeDefaultLorebook(id: string) {
    if (!state.excludedDefaultLorebookIds.value.includes(id)) state.excludedDefaultLorebookIds.value = [...state.excludedDefaultLorebookIds.value, id]
  }

  async function aiCraftWorld() {
    const prompt = (state.aiSeed.value || state.customWorldName.value || state.customWorldDesc.value).trim()
    if (!prompt) return
    state.craftingWorld.value = true
    try {
      const res = await generationApi.generateWorld(prompt, state.gameLanguage.value, state.selectedRuleId.value)
      if (res.ok === false || res.error) throw new Error(res.error || t('requestFailed'))
      const parsed = extractGeneratedWorldResult(res)
      state.generatedWorldId.value = parsed.worldId
      if (parsed.worldName) state.customWorldName.value = parsed.worldName
      if (parsed.combinedDesc) state.customWorldDesc.value = parsed.combinedDesc
      state.generatedWorldPreview.value = parsed.preview
      hooks.invalidateWorldLorebooks(parsed.worldId)
      if (parsed.worldId) {
        state.lorebookPolicy.value = 'world_default'
        void loadWorldLorebooks(parsed.worldId)
      }
      void loadAllLorebooks()
      toast.success(t('aiGenerateWorld'))
    } catch (err) { toast.error(errorMessage(err)) } finally { state.craftingWorld.value = false }
  }

  async function aiCraftRule() {
    const prompt = (state.aiSeed.value || state.customWorldDesc.value || state.customWorldName.value).trim()
    if (!prompt) return
    state.craftingRule.value = true
    try {
      const res = await generationApi.generateRule(prompt, state.gameLanguage.value, state.selectedRuleId.value)
      if (res.ok === false || res.error) throw new Error(res.error || t('requestFailed'))
      const rList = await catalogApi.rules(state.gameLanguage.value)
      state.rules.value = rList.rules || []
      if (res.rule_id) state.selectedRuleId.value = res.rule_id
      toast.success(t('createCustomRule'))
    } catch (err) { toast.error(errorMessage(err)) } finally { state.craftingRule.value = false }
  }

  async function loadOptions() {
    const requestSeq = ++optionsLoadSeq
    const requestLanguage = state.gameLanguage.value
    state.loading.value = true
    state.loadError.value = ''
    try {
      const [r, w, c] = await Promise.allSettled([catalogApi.rules(requestLanguage), catalogApi.worlds(requestLanguage), charactersApi.listCards(), settingsStore.load().catch(() => null)])
      if (requestSeq !== optionsLoadSeq) return
      if (state.gameLanguage.value !== requestLanguage) {
        // The language changed while the first load was in flight: reload for
        // the new language instead of applying the stale catalog.
        void loadOptions()
        return
      }
      if (r.status === 'fulfilled') {
        state.rules.value = r.value.rules || []
        if (!state.selectedRuleId.value && state.rules.value.length) {
          autoFill(() => { state.selectedRuleId.value = state.rules.value[0]!.rule_id })
        }
      }
      if (w.status === 'fulfilled') state.worlds.value = w.value.templates || w.value.worlds || []
      if (c.status === 'fulfilled') state.cards.value = c.value.cards || []
      if (r.status === 'rejected' && w.status === 'rejected' && !state.rules.value.length && !state.worlds.value.length) {
        state.loadError.value = errorMessage(r.reason)
        return
      }
      if (!state.hasSavedDraft.value) hooks.applyGameDefaultsFromSettings()

      const qSeed = String(route.query.seed || '')
      const qWorld = String(route.query.world || route.query.world_id || '')
      const qRuleTarget = resolveCreateRuleFromQuery(route.query as Record<string, unknown>, state.rules.value)
      const launchTarget = launchTargetFromQuery(route.query as Record<string, unknown>)
      if (qSeed) {
        autoFill(() => {
          state.step.value = 1
          state.launchMode.value = 'seed'
          state.seedCode.value = qSeed
        })
      } else if (launchTarget) {
        autoFill(() => {
          state.step.value = 1
          state.launchMode.value = 'adventure'
          state.adventureWorldId.value = ''
        })
        await state.adventureSelection.initializeLaunch(launchTarget, state.rules.value, autoFill)
        autoFill(() => {
          if (state.selectedAdventure.value) {
            state.adventureWorldName.value = String(state.selectedAdventure.value.title || state.selectedAdventure.value.name || state.selectedAdventure.value.adventure_id)
            state.adventureWorldDesc.value = String(state.selectedAdventure.value.opening_prompt || state.selectedAdventure.value.summary || state.selectedAdventure.value.description || '')
          }
          state.lorebookPolicy.value = state.activeWorldId.value ? 'world_default' : 'blank'
        })
      } else if (qWorld) {
        autoFill(() => {
          state.step.value = 1
          const matched = state.worlds.value.find(item => state.worldIdOf(item) === qWorld)
          if (matched) { state.launchMode.value = 'template'; selectWorldTemplate(matched) }
        })
      } else if (state.launchMode.value === 'template' && !state.selectedWorldId.value && state.worlds.value.length) {
        autoFill(() => { selectWorldTemplate(state.worlds.value[0]!) })
      }
      if (qRuleTarget && !qSeed) {
        autoFill(() => {
          state.selectedRuleId.value = qRuleTarget.ruleId
          if (qRuleTarget.isGal) {
            state.soloMode.value = true
            state.storyMode.value = 'dialogue'
          }
        })
      }
      await Promise.allSettled([loadWorldLorebooks(state.activeWorldId.value), loadAllLorebooks()])
      if (requestSeq !== optionsLoadSeq) return
      state.catalogueReady.value = true
      state.catalogueSettled.value = true
    } finally { if (requestSeq === optionsLoadSeq) state.loading.value = false }
  }

  watch(state.activeWorldId, (id) => { state.excludedDefaultLorebookIds.value = []; void loadWorldLorebooks(id) })
  watch(state.lorebookPolicy, (pol) => { if (pol === 'custom' && !state.allLorebooks.value.length) void loadAllLorebooks() })
  watch(state.selectedRuleId, (ruleId) => {
    const linked = galLinkageForActiveRule(ruleId, { playMode: state.launchMode.value === 'adventure' ? 'adventure' : (state.isGalRule.value ? 'gal' : 'free'), solo: state.soloMode.value })
    autoFill(() => {
      if (linked) state.soloMode.value = linked.solo
      if (ruleId === GAL_RULE_ID) {
        state.soloMode.value = true
        if (state.storyMode.value === 'prose') state.storyMode.value = 'dialogue'
      }
    })
  }, { immediate: true })
  watch([state.selectedRuleId, state.gameLanguage], () => { void syncRuleBuilder() }, { immediate: true })
  watch(state.gameLanguage, async (lang, prev) => {
    if (!state.catalogueReady.value || lang === prev) return
    const requestSeq = ++languageLoadSeq
    try {
      const [wRes, rRes] = await Promise.all([catalogApi.worlds(lang), catalogApi.rules(lang)])
      if (requestSeq !== languageLoadSeq || state.gameLanguage.value !== lang) return
      state.worlds.value = wRes.templates || wRes.worlds || []
      state.rules.value = rRes.rules || []
    } catch { /* keep last usable catalog */ }
  })

  return {
    syncRuleBuilder,
    loadWorldLorebooks,
    loadAllLorebooks,
    switchLaunchMode,
    selectWorldTemplate,
    handleSelectAdventure,
    toggleLorebook,
    excludeDefaultLorebook,
    aiCraftWorld,
    aiCraftRule,
    loadOptions,
  }
}

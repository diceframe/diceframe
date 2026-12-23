import { computed } from 'vue'
import { generateLoreOnServer, generateScenarioOnServer, parseLoreTextOnServer } from '../api'
import { townSound } from '../sound'
import type { WizardState } from './useWizardState'

export function useWizardStory(state: WizardState) {
  const {
    store,
    themeId,
    townName,
    artStylePreset,
    artStyleCustomPrompt,
    customLoreEntries,
    activeLoreDrawer,
    loreTitle,
    loreKeywords,
    loreBody,
    loreAiTopic,
    generatingLore,
    selectedLorebooks,
    scenarioSource,
    scenarioPrompt,
    customScenarioTitle,
    customScenarioHook,
    customScenarioPhases,
    generatingScenario,
    activeThemeObj,
  } = state

  const selectedDfLorebookObjs = computed(() =>
    store.dfLorebooks.filter((lb) => selectedLorebooks.value.includes(lb.id)),
  )

  function toggleLoreDrawer(kind: 'manual' | 'ai' | 'df') {
    townSound.click()
    activeLoreDrawer.value = activeLoreDrawer.value === kind ? 'none' : kind
  }

  function tweakBuiltinScenario() {
    townSound.click()
    customScenarioTitle.value = activeThemeObj.value?.scenarioTitle || activeThemeObj.value?.name || ''
    customScenarioHook.value = activeThemeObj.value?.scenarioHook || activeThemeObj.value?.subtitle || ''
    scenarioSource.value = 'custom'
  }

  function addManualLore() {
    if (!loreBody.value.trim()) return
    customLoreEntries.value.push({
      id: `lore-${Date.now().toString(36)}`,
      title: loreTitle.value.trim() || `#${customLoreEntries.value.length + 1}`,
      keywords: loreKeywords.value
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
      content: loreBody.value.trim(),
      source: 'manual',
    })
    loreTitle.value = ''
    loreKeywords.value = ''
    loreBody.value = ''
    activeLoreDrawer.value = 'none'
  }

  function removeLore(id: string) {
    customLoreEntries.value = customLoreEntries.value.filter((e) => e.id !== id)
  }

  async function handleGenerateLore() {
    const topic = loreAiTopic.value.trim() || townName.value || 'Mystery Town'
    if (generatingLore.value) return
    generatingLore.value = true
    try {
      const styleObj = store.copy.v4.wizardArtStyles.find((s) => s.id === artStylePreset.value)
      const res = await generateLoreOnServer({
        topic,
        styleHint: artStyleCustomPrompt.value.trim() || styleObj?.prompt || '',
        language: store.locale,
      })
      if (res.ok && res.entries?.length) {
        customLoreEntries.value = [...customLoreEntries.value, ...res.entries]
        loreAiTopic.value = ''
        activeLoreDrawer.value = 'none'
      }
    } finally {
      generatingLore.value = false
    }
  }

  async function handleLoreFileUpload(e: Event) {
    const input = e.target as HTMLInputElement
    const file = input.files?.[0]
    if (!file) return
    const text = await file.text()
    const entries = await parseLoreTextOnServer(text, file.name)
    if (entries.length > 0) customLoreEntries.value = [...customLoreEntries.value, ...entries]
    input.value = ''
  }

  async function handleGenerateScenario() {
    if (!scenarioPrompt.value.trim() || generatingScenario.value) return
    generatingScenario.value = true
    try {
      const res = await generateScenarioOnServer({
        prompt: scenarioPrompt.value.trim(),
        themeId: themeId.value,
        language: store.locale,
      })
      if (res.ok && res.scenario) {
        customScenarioTitle.value = res.scenario.title
        customScenarioHook.value = res.scenario.hook
        customScenarioPhases.value = res.scenario.phases || []
      }
    } finally {
      generatingScenario.value = false
    }
  }

  function toggleLorebook(worldId: string) {
    townSound.click()
    if (selectedLorebooks.value.includes(worldId)) {
      selectedLorebooks.value = selectedLorebooks.value.filter((id) => id !== worldId)
    } else {
      selectedLorebooks.value = [...selectedLorebooks.value, worldId]
    }
  }

  return {
    selectedDfLorebookObjs,
    toggleLoreDrawer,
    tweakBuiltinScenario,
    addManualLore,
    removeLore,
    handleGenerateLore,
    handleLoreFileUpload,
    handleGenerateScenario,
    toggleLorebook,
  }
}

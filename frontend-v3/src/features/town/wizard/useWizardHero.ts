import { townSound } from '../sound'
import type { PlayerOrigin, TownSkillName } from '../types'
import { avatarStatsForOrigin } from './wizardConstants'
import { SPRITE21_STYLE_HINT, buildSprite21PromptText } from './wizardHelpers'
import type { WizardState } from './useWizardState'

export function useWizardHero(state: WizardState, deps: { loadHeroSprite: (url: string, fallbackPortrait?: string) => void }) {
  const {
    store,
    playerName,
    origin,
    avatarStats,
    playerAvatarUrl,
    uploadingHeroPortrait,
    uploadingHeroSprite,
    useTokenMode,
    generatingArt,
    heroArtExtra,
    townName,
    activeThemeObj,
    artStylePreset,
    artStyleCustomPrompt,
  } = state
  const { loadHeroSprite } = deps

  async function handleHeroPortraitUpload(e: Event) {
    const input = e.target as HTMLInputElement
    const file = input.files?.[0]
    if (!file) return
    uploadingHeroPortrait.value = true
    try {
      const url = await store.uploadCustomPortraitFile(file)
      if (url) {
        playerAvatarUrl.value = url
        useTokenMode.value = true
      } else {
        store.notify(store.copy.v4.uploadFailedToast)
      }
    } finally {
      uploadingHeroPortrait.value = false
      input.value = ''
    }
  }

  async function handleHeroSpriteUpload(e: Event) {
    const input = e.target as HTMLInputElement
    const file = input.files?.[0]
    if (!file) return
    uploadingHeroSprite.value = true
    try {
      const res = await store.uploadCustomSpriteFile(file)
      if (res?.spriteSheetUrl) {
        useTokenMode.value = false
        loadHeroSprite(res.spriteSheetUrl)
        if (!playerAvatarUrl.value.startsWith('/api/town/custom-portraits/')) {
          playerAvatarUrl.value = res.portraitUrl
        }
      } else {
        store.notify(store.copy.v4.uploadFailedToast)
      }
    } finally {
      uploadingHeroSprite.value = false
      input.value = ''
    }
  }

  async function handleAiGenHeroPortrait() {
    if (generatingArt.value) return
    generatingArt.value = true
    try {
      const styleObj = store.copy.v4.wizardArtStyles.find((s) => s.id === artStylePreset.value)
      const res = await store.generateTownArt({
        kind: 'portrait',
        prompt: `${playerName.value || 'Traveler'}, ${store.copy.wizardOrigins[origin.value].title}, ${townName.value || activeThemeObj.value?.name || ''}`,
        styleHint: artStyleCustomPrompt.value.trim() || styleObj?.prompt || '',
        extraInstructions: heroArtExtra.value.trim(),
      })
      if (res.ok && res.portraitUrl) {
        playerAvatarUrl.value = res.portraitUrl
        useTokenMode.value = true
      }
    } finally {
      generatingArt.value = false
    }
  }

  async function handleAiGenHeroSprite21() {
    if (generatingArt.value) return
    generatingArt.value = true
    try {
      const res = await store.generateTownArt({
        kind: 'sprite21',
        prompt: `${playerName.value || 'Traveler'}, ${store.copy.wizardOrigins[origin.value].title}`,
        styleHint: SPRITE21_STYLE_HINT,
        extraInstructions: heroArtExtra.value.trim(),
      })
      if (res.ok && res.spriteSheetUrl) {
        useTokenMode.value = false
        loadHeroSprite(res.spriteSheetUrl)
        if (res.portraitUrl && !playerAvatarUrl.value) {
          playerAvatarUrl.value = res.portraitUrl
        }
      }
    } finally {
      generatingArt.value = false
    }
  }

  async function copySprite21Prompt(customLabel?: string, extraNote?: string) {
    const targetLabel = (customLabel || playerName.value || 'Traveler').trim()
    const extra = (extraNote !== undefined ? extraNote : heroArtExtra.value).trim()
    const promptText = buildSprite21PromptText(targetLabel, extra)
    try {
      await navigator.clipboard.writeText(promptText)
      store.notify(store.copy.v4.copySpritePromptToast)
    } catch {
      store.notify(store.copy.v4.copySpritePromptToast)
    }
  }

  function selectOrigin(nextOrigin: PlayerOrigin) {
    townSound.click()
    origin.value = nextOrigin
    avatarStats.value = avatarStatsForOrigin(nextOrigin)
  }

  function setStat(skill: TownSkillName, val: number) {
    townSound.click()
    avatarStats.value[skill] = Math.max(1, Math.min(5, val))
  }

  return {
    handleHeroPortraitUpload,
    handleHeroSpriteUpload,
    handleAiGenHeroPortrait,
    handleAiGenHeroSprite21,
    copySprite21Prompt,
    selectOrigin,
    setStat,
  }
}

import { computed, watch } from 'vue'
import type { TownThemeSummary } from '../types'
import { renderHd2dPreviewDataUrl } from '../hd2d/hd2dPreview'
import { townSound } from '../sound'
import { drawSheetPreview, withSpriteCacheBust } from './wizardHelpers'
import type { WizardState } from './useWizardState'

export function useWizardPreview(state: WizardState) {
  const {
    themeId,
    hd2dTopology,
    seed,
    heroCanvas,
    npcCanvas,
    selectedSkinUrl,
    playerAvatarUrl,
    orderedWardrobe,
    editingNpc,
  } = state

  let heroImg: CanvasImageSource | null = null
  let npcImg: CanvasImageSource | null = null
  let npcLoadedUrl = ''
  let heroTimer: number | null = null
  let heroFrame = 0

  const liveHd2dPreviewUrl = computed(() =>
    renderHd2dPreviewDataUrl(themeId.value, hd2dTopology.value, seed.value.trim() || 'SEED-1', 460, 250),
  )

  function themeCardPreview(th: TownThemeSummary): string {
    return renderHd2dPreviewDataUrl(th.id, th.defaultTopology, th.default_seed || 'CARD-1', 360, 190)
  }

  function loadNpcSprite(url?: string) {
    const clean = (url || '').trim()
    if (!clean) {
      npcImg = null
      npcLoadedUrl = ''
      return
    }
    if (clean === npcLoadedUrl && npcImg) return
    npcLoadedUrl = clean
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => {
      if (npcLoadedUrl === clean) {
        npcImg = img
      }
    }
    img.src = withSpriteCacheBust(clean)
  }

  watch(
    () => editingNpc.value?.spriteSheetUrl,
    (url) => {
      loadNpcSprite(url)
    },
    { immediate: true },
  )

  function loadHeroSprite(url: string, fallbackPortrait?: string) {
    if (!url) return
    selectedSkinUrl.value = url
    if (fallbackPortrait && !playerAvatarUrl.value) {
      playerAvatarUrl.value = fallbackPortrait
    }
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => {
      if (selectedSkinUrl.value === url) {
        heroImg = img
      }
    }
    img.src = withSpriteCacheBust(url)
  }

  function cycleHeroSkin(delta: number) {
    const list = orderedWardrobe.value
    if (!list.length) return
    townSound.click()
    const idx = Math.max(0, list.findIndex((w) => w.spriteSheetUrl === selectedSkinUrl.value))
    const next = list[(idx + delta + list.length) % list.length]
    loadHeroSprite(next.spriteSheetUrl)
    if (!playerAvatarUrl.value.startsWith('/api/town/custom-portraits/')) {
      playerAvatarUrl.value = next.portraitUrl
    }
  }

  function tickHeroCanvas() {
    const col = heroFrame % 6
    heroFrame = (heroFrame + 1) % 6
    drawSheetPreview(heroCanvas.value, heroImg, col, 34)
    drawSheetPreview(npcCanvas.value, npcImg, col, 24)
  }

  function startHeroAnimation() {
    heroTimer = window.setInterval(tickHeroCanvas, 135)
  }

  function stopHeroAnimation() {
    if (heroTimer) window.clearInterval(heroTimer)
  }

  return {
    liveHd2dPreviewUrl,
    themeCardPreview,
    loadNpcSprite,
    loadHeroSprite,
    cycleHeroSkin,
    startHeroAnimation,
    stopHeroAnimation,
  }
}

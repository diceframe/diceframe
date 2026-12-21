import { computed, type Ref } from 'vue'
import { useThemeState } from '@/lib/theme'
import type { GameDetail } from '@/api/types'

const RULE_DEFAULT_SCENE_IDS: Record<string, string[]> = {
  dnd5e: ['dnd5e', 'dnd2024_srd'],
  dnd2024_srd: ['dnd5e', 'dnd2024_srd'],
  freeform_fantasy: ['freeform_fantasy'],
  freeform_coc: ['freeform_coc'],
  freeform_cyberpunk: ['freeform_cyberpunk'],
  freeform_wuxia: ['freeform_wuxia'],
  tavern_free: ['tavern_free'],
}

export function usePlayBackdrop(game: Ref<GameDetail | null>, sceneBackdropUrl: Ref<string>) {
  const { previews, ruleScenePreviewUrl } = useThemeState()
  const ruleSceneKey = computed(() => String(game.value?.rule_id || '').trim().toLowerCase())
  const sceneRef = computed(() => {
    const raw = (game.value as Record<string, unknown> | null)?.scene_image
    return raw && typeof raw === 'object' ? raw as Record<string, unknown> : null
  })
  const usesRuleScenePreview = computed(() => {
    const ref = sceneRef.value
    const kind = String(ref?.kind || '')
    if (!kind) return true
    if (kind !== 'builtin') return false
    const id = String(ref?.id || '').trim().toLowerCase()
    if (!id) return true
    return (RULE_DEFAULT_SCENE_IDS[ruleSceneKey.value] || [ruleSceneKey.value]).includes(id)
  })
  const playBackdropUrl = computed(() => {
    if (!game.value) return previews.atmosphere
    if (usesRuleScenePreview.value) return ruleScenePreviewUrl(game.value.rule_id)
    return sceneBackdropUrl.value || ruleScenePreviewUrl(game.value.rule_id)
  })
  return { playBackdropUrl }
}

import { describe, expect, it } from 'vitest'
import { BACKGROUND_PRESETS } from '../backgroundPresets'
import { initTheme, resetBackgroundImage, selectBackgroundPreset, useThemeState } from '../theme'

describe('built-in background presets', () => {
  it('provides three distinct 16:9-capable presets for every background slot', () => {
    for (const [slot, presets] of Object.entries(BACKGROUND_PRESETS)) {
      expect(presets, slot).toHaveLength(3)
      expect(new Set(presets.map(p => p.id)).size, slot).toBe(3)
      expect(new Set(presets.map(p => p.url)).size, slot).toBe(3)
      for (const preset of presets) {
        expect(preset.url.startsWith('/shared-assets/ui/')).toBe(true)
        expect(preset.thumb.startsWith('/shared-assets/ui/')).toBe(true)
      }
      const generated = presets.slice(1)
      expect(generated.every(p => p.url.includes('/shared-assets/ui/presets/seedream/'))).toBe(true)
      expect(generated.every(p => p.thumb.includes('/shared-assets/ui/presets/seedream/thumbs/'))).toBe(true)
    }
  })

  it('persists a selected preset and restores the classic artwork on reset', async () => {
    localStorage.removeItem('diceframe_background_preset_v3')
    initTheme()
    const state = useThemeState()

    await selectBackgroundPreset('scene-dnd5e', 'dragon-spire')

    expect(state.selectedPresets['scene-dnd5e']).toBe('dragon-spire')
    expect(state.previews['scene-dnd5e']).toBe('/shared-assets/ui/presets/seedream/scene-dnd5e-dragon-spire.webp')
    expect(JSON.parse(localStorage.getItem('diceframe_background_preset_v3') || '{}')['scene-dnd5e']).toBe('dragon-spire')

    await resetBackgroundImage('scene-dnd5e')

    expect(state.selectedPresets['scene-dnd5e']).toBe('classic')
    expect(state.previews['scene-dnd5e']).toBe('/shared-assets/ui/dnd-ashen-throne.webp')
  })
})

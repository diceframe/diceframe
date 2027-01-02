import type { BackgroundSlot } from './theme'

const PRESET_KEY = 'diceframe_background_preset_v3'

export interface BackgroundPreset {
  id: string
  url: string
  thumb: string
  labelKey: string
}

const SEEDREAM_ROOT = '/shared-assets/ui/presets/seedream'

function seedreamPreset(slot: BackgroundSlot, variant: string, labelKey: string): BackgroundPreset {
  const file = `${slot}-${variant}.webp`
  return {
    id: variant,
    url: `${SEEDREAM_ROOT}/${file}`,
    thumb: `${SEEDREAM_ROOT}/thumbs/${file}`,
    labelKey,
  }
}

function classicPreset(id: string, url: string): BackgroundPreset {
  return { id, url, thumb: url, labelKey: 'backgroundPresetClassic' }
}

export const BACKGROUND_PRESETS: Record<BackgroundSlot, BackgroundPreset[]> = {
  login: [
    classicPreset('classic', '/shared-assets/ui/campaign-mountain-city.jpg'),
    seedreamPreset('login', 'mist-gate', 'backgroundPresetSeedreamA'),
    seedreamPreset('login', 'star-harbor', 'backgroundPresetSeedreamB'),
  ],
  atmosphere: [
    classicPreset('classic', '/shared-assets/ui/dark-fantasy-atmosphere.jpg'),
    seedreamPreset('atmosphere', 'candle-library', 'backgroundPresetSeedreamA'),
    seedreamPreset('atmosphere', 'moon-forest', 'backgroundPresetSeedreamB'),
  ],
  'scene-dnd5e': [
    classicPreset('classic', '/shared-assets/ui/dnd-ashen-throne.webp'),
    seedreamPreset('scene-dnd5e', 'dragon-spire', 'backgroundPresetSeedreamA'),
    seedreamPreset('scene-dnd5e', 'sunken-crypt', 'backgroundPresetSeedreamB'),
  ],
  'scene-freeform-fantasy': [
    classicPreset('classic', '/shared-assets/ui/rules/rule-freeform-fantasy.webp'),
    seedreamPreset('scene-freeform-fantasy', 'floating-isles', 'backgroundPresetSeedreamA'),
    seedreamPreset('scene-freeform-fantasy', 'fae-wood', 'backgroundPresetSeedreamB'),
  ],
  'scene-freeform-coc': [
    classicPreset('classic', '/shared-assets/ui/rules/rule-freeform-coc.webp'),
    seedreamPreset('scene-freeform-coc', 'fog-pier', 'backgroundPresetSeedreamA'),
    seedreamPreset('scene-freeform-coc', 'old-archive', 'backgroundPresetSeedreamB'),
  ],
  'scene-freeform-cyberpunk': [
    classicPreset('classic', '/shared-assets/ui/rules/rule-freeform-cyberpunk.webp'),
    seedreamPreset('scene-freeform-cyberpunk', 'neon-alley', 'backgroundPresetSeedreamA'),
    seedreamPreset('scene-freeform-cyberpunk', 'sky-bridge', 'backgroundPresetSeedreamB'),
  ],
  'scene-freeform-wuxia': [
    classicPreset('classic', '/shared-assets/ui/rules/rule-freeform-wuxia.webp'),
    seedreamPreset('scene-freeform-wuxia', 'cloud-pavilion', 'backgroundPresetSeedreamA'),
    seedreamPreset('scene-freeform-wuxia', 'river-swordsman', 'backgroundPresetSeedreamB'),
  ],
  'scene-tavern-free': [
    classicPreset('classic', '/shared-assets/ui/rules/rule-tavern-free.webp'),
    seedreamPreset('scene-tavern-free', 'hearth-inn', 'backgroundPresetSeedreamA'),
    seedreamPreset('scene-tavern-free', 'harbor-taproom', 'backgroundPresetSeedreamB'),
  ],
  ruins: [
    classicPreset('classic', '/shared-assets/ui/campaign-moonlit-ruins.jpg'),
    seedreamPreset('ruins', 'moon-temple', 'backgroundPresetSeedreamA'),
    seedreamPreset('ruins', 'drowned-citadel', 'backgroundPresetSeedreamB'),
  ],
}

export function defaultBackgroundPresetId(slot: BackgroundSlot): string {
  return BACKGROUND_PRESETS[slot][0]?.id || 'classic'
}

export function backgroundPresetFor(slot: BackgroundSlot, id: string): BackgroundPreset {
  const presets = BACKGROUND_PRESETS[slot]
  return presets.find(preset => preset.id === id) || presets[0]!
}

export function readBackgroundPresetSelection(): Record<BackgroundSlot, string> {
  const base = Object.fromEntries(
    Object.keys(BACKGROUND_PRESETS).map(slot => [slot, defaultBackgroundPresetId(slot as BackgroundSlot)]),
  ) as Record<BackgroundSlot, string>
  try {
    const saved = JSON.parse(localStorage.getItem(PRESET_KEY) || '{}') as Record<string, unknown>
    for (const slot of Object.keys(BACKGROUND_PRESETS) as BackgroundSlot[]) {
      const id = String(saved?.[slot] || '')
      if (BACKGROUND_PRESETS[slot].some(preset => preset.id === id)) base[slot] = id
    }
  } catch { /* ignore */ }
  return base
}

export function persistBackgroundPresetSelection(selection: Record<BackgroundSlot, string>) {
  try { localStorage.setItem(PRESET_KEY, JSON.stringify(selection)) } catch { /* ignore */ }
}

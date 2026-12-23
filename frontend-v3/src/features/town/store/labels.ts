import type { TownCopy } from '../copy'
import type { TownNpc, TownSaveData } from '../types'

const ITEM_ICON_NAMES: Record<string, string> = {
  seed_wheat: 'seed',
  seed_berry: 'seed',
  wheat: 'wheat',
  berry: 'berry',
  bread: 'bread',
  ale: 'ale',
  grilled_fish: 'dish',
  carp_feast: 'dish',
  wood: 'wood',
  iron_ore: 'ore',
  silver_ore: 'ore',
  crystal: 'crystal',
  steel_ingot: 'ingot',
  river_fish: 'fish',
  golden_carp: 'fish',
  fence: 'fence',
  brew_barrel: 'barrel',
  lamp: 'lamp',
  flower_pot: 'pot',
  shop_stall: 'stall',
}

export function resolveItemIconName(itemId: string): string {
  return ITEM_ICON_NAMES[itemId] ?? 'bag'
}

export function resolveItemLabel(
  itemId: string,
  town: TownSaveData | null | undefined,
  copy: TownCopy,
): string {
  const fromTheme = town?.themeLabels?.items?.[itemId]
  if (fromTheme) return fromTheme
  return copy.items[itemId] ?? itemId
}

export function resolveLandmarkLabel(
  key: string,
  town: TownSaveData | null | undefined,
  copy: TownCopy,
): string {
  const fromTheme = town?.themeLabels?.landmarks?.[key]
  if (fromTheme) return fromTheme
  return copy.structures[key] ?? key
}

export function resolveNpcRoleLabel(npc: TownNpc, copy: TownCopy): string {
  return npc.roleTitle || copy.roles[npc.roleKey] || npc.roleKey
}

export function resolveNpcPersonalityText(npc: TownNpc, copy: TownCopy): string {
  return npc.personality || copy.personalities[npc.personalityKey] || ''
}

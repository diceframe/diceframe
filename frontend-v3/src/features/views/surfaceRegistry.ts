import type { Component } from 'vue'
import ActionBar from './surfaces/ActionBar.vue'
import CharacterSheetBlock from './surfaces/CharacterSheetBlock.vue'
import ChoiceDialog from './surfaces/ChoiceDialog.vue'
import CompendiumEntry from './surfaces/CompendiumEntry.vue'
import ItemCard from './surfaces/ItemCard.vue'
import LedgerCard from './surfaces/LedgerCard.vue'
import MonsterCard from './surfaces/MonsterCard.vue'
import SpellCard from './surfaces/SpellCard.vue'
import ViewSurface from './ViewSurface.vue'

export const VIEW_SURFACE_NAMES = [
  'character_sheet_block',
  'item_card',
  'spell_card',
  'monster_card',
  'action_bar',
  'ledger_card',
  'choice_dialog',
  'compendium_entry',
] as const

const SURFACE_COMPONENTS = new Map<string, Component>([
  ['action_bar', ActionBar],
  ['character_sheet_block', CharacterSheetBlock],
  ['choice_dialog', ChoiceDialog],
  ['compendium_entry', CompendiumEntry],
  ['item_card', ItemCard],
  ['ledger_card', LedgerCard],
  ['monster_card', MonsterCard],
  ['spell_card', SpellCard],
])

/** Surface host for one projected surface; unknown names fall back to the generic renderer. */
export function surfaceComponent(surface: string): Component {
  return SURFACE_COMPONENTS.get(String(surface || '')) || ViewSurface
}

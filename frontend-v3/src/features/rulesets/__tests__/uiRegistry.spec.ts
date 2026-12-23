import type { Component } from 'vue'
import { beforeEach, describe, expect, it } from 'vitest'
import { BATTLEMAP_BACKDROPS } from '@/features/tactical-scene/battlemapBackdrops'
import { registerDnd2024Ui } from '../dnd2024/registerUi'
import {
  registerRulesetUi,
  resetRulesetUiRegistry,
  resolveDefaultBattlemap,
  resolveRulesetUi,
} from '../uiRegistry'

const Stage = { name: 'Stage' } as Component
const Banner = { name: 'Banner' } as Component

describe('ruleset uiRegistry', () => {
  beforeEach(() => {
    resetRulesetUiRegistry()
  })

  it('resolves a registration by any declared id and prefers earlier candidates', () => {
    const registration = {
      ids: ['dnd2024_srd', 'core:dnd2024'],
      combatStage: Stage,
      decisionBanner: Banner,
    }
    registerRulesetUi(registration)
    expect(resolveRulesetUi('core:dnd2024', 'dnd2024_srd')).toBe(registration)
    expect(resolveRulesetUi('', 'dnd2024_srd')).toBe(registration)
    expect(resolveRulesetUi('freeform_coc')).toBeNull()
  })

  it('prefers the matching id battlemap and falls back to the first resolver then fantasy', () => {
    registerRulesetUi({
      ids: ['core:dnd2024'],
      defaultBattlemap: ruleId => (ruleId === 'freeform_wuxia' ? 'wuxia.png' : 'fantasy.png'),
    })
    registerRulesetUi({ ids: ['custom_rule'], defaultBattlemap: () => 'custom.png' })

    expect(resolveDefaultBattlemap('freeform_wuxia')).toBe('wuxia.png')
    expect(resolveDefaultBattlemap('custom_rule', 'custom_rule')).toBe('custom.png')

    resetRulesetUiRegistry()
    expect(resolveDefaultBattlemap('dnd2024_srd')).toBe(BATTLEMAP_BACKDROPS.fantasy)
  })

  it('dnd2024 registers its play drawer panels, builder and genre battlemap defaults', () => {
    registerDnd2024Ui()
    const ui = resolveRulesetUi('core:dnd2024')
    expect(ui?.combatStage).toBeTruthy()
    expect(ui?.decisionBanner).toBeTruthy()
    expect(ui?.encounterPrep).toBeTruthy()
    expect(ui?.fieldPanel).toBeTruthy()
    expect(ui?.authoritativeBuilder).toBeTruthy()
    expect(resolveRulesetUi('dnd2024_srd')).toBe(ui)
    expect(resolveDefaultBattlemap('freeform_wuxia')).toBe(BATTLEMAP_BACKDROPS.wuxia)
    expect(resolveDefaultBattlemap('dnd2024_srd')).toBe(BATTLEMAP_BACKDROPS.fantasy)
  })
})

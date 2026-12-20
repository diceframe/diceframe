import { describe, expect, it } from 'vitest'
import { BATTLEMAP_BACKDROPS, defaultBattlemapForRule } from '../battlemapAssets'

describe('defaultBattlemapForRule', () => {
  it('selects genre-appropriate default battlemap artwork for each rule family', () => {
    expect(defaultBattlemapForRule('dnd2024_srd')).toBe(BATTLEMAP_BACKDROPS.fantasy)
    expect(defaultBattlemapForRule('freeform_wuxia')).toBe(BATTLEMAP_BACKDROPS.wuxia)
    expect(defaultBattlemapForRule('freeform_coc')).toBe(BATTLEMAP_BACKDROPS.noir)
    expect(defaultBattlemapForRule('freeform_cyberpunk')).toBe(BATTLEMAP_BACKDROPS.cyberpunk)
    expect(defaultBattlemapForRule('')).toBe(BATTLEMAP_BACKDROPS.fantasy)
  })
})

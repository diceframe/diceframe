import { describe, expect, it } from 'vitest'
import {
  DEFAULT_FALLBACK_SHEET,
  propTargetHeight,
  resolveBackgroundUrl,
  resolveNpcSheetUrl,
  resolveSceneThemeKey,
  resolveTmjUrl,
  sheetKeyForUrl,
} from '../engine/sceneAssets'
import type { TownNpc } from '../types'

function npc(partial: Partial<TownNpc>): TownNpc {
  return { id: 'npc-one', name: 'One', ...partial } as TownNpc
}

describe('town scene assets helpers', () => {
  it('derives stable sheet texture keys', () => {
    expect(sheetKeyForUrl('/a/b.webp')).toBe(sheetKeyForUrl('/a/b.webp'))
    expect(sheetKeyForUrl('/a/b.webp')).not.toBe(sheetKeyForUrl('/a/c.webp'))
    expect(sheetKeyForUrl('/a/b.webp')).toMatch(/^wx21_/)
  })

  it('resolves npc sheet urls with fallback pools', () => {
    const raw = 'https://cdn.example/custom.webp'
    expect(resolveNpcSheetUrl(npc({ spriteSheetUrl: raw }), 'qingyun', 0)).toBe(raw)
    expect(resolveNpcSheetUrl(npc({ spriteSheetUrl: '/worlds/bianjing/x.webp' }), 'qingyun', 0)).toContain(
      '/worlds/qingyun/characters/shen_shuang/',
    )
    expect(resolveNpcSheetUrl(npc({ id: 'npc-aelin' }), 'qingyun', 0)).toContain(
      '/worlds/qingyun/characters/',
    )
    expect(resolveNpcSheetUrl(npc({ id: 'npc-unknown' }), 'mistbrook', 1)).toContain(
      '/worlds/mistbrook/characters/maeve/',
    )
    expect(DEFAULT_FALLBACK_SHEET).toContain('/worlds/qingyun/characters/shen_shuang/')
  })

  it('resolves theme keys and legacy asset fallbacks', () => {
    expect(resolveSceneThemeKey('qingyun')).toBe('qingyun')
    expect(resolveSceneThemeKey('bianjing')).toBe('qingyun')
    expect(resolveSceneThemeKey('mistbrook')).toBe('mistbrook')
    expect(resolveSceneThemeKey(undefined)).toBe('mistbrook')

    expect(resolveTmjUrl('/custom/map.tmj', 'qingyun')).toBe('/custom/map.tmj')
    expect(resolveTmjUrl('/worlds/bianjing/map.tmj', 'qingyun')).toBe(
      '/shared-assets/town-assets/worlds/qingyun/map.tmj',
    )
    expect(resolveBackgroundUrl('/custom/bg.png', 'qingyun', '/fallback.png')).toBe('/custom/bg.png')
    expect(resolveBackgroundUrl('/world_map.png', 'qingyun', '/fallback.png')).toBe('/fallback.png')
  })

  it('maps prop kinds to sprite target heights', () => {
    expect(propTargetHeight('stall')).toBe(112)
    expect(propTargetHeight('lantern_post')).toBe(96)
    expect(propTargetHeight('noticeboard')).toBe(84)
    expect(propTargetHeight('campfire')).toBe(72)
    expect(propTargetHeight('bench')).toBe(66)
  })
})

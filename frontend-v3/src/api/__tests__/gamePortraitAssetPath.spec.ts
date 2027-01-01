import { describe, expect, it } from 'vitest'
import { gamePortraitAssetPath } from '../sceneImages'

describe('gamePortraitAssetPath', () => {
  it('routes upload and generated portraits through game-scoped routes when gameKey is set', () => {
    expect(gamePortraitAssetPath('web|g|bot', { kind: 'upload', asset_id: 'abc' })).toBe('/games/web%7Cg%7Cbot/avatars/abc')
    expect(gamePortraitAssetPath('web|g|bot', { kind: 'generated', asset_id: 'gen1' })).toBe('/games/web%7Cg%7Cbot/generated-images/gen1')
    expect(gamePortraitAssetPath('g1', { kind: 'plugin', plugin_id: 'p', path: 'assets/a b.png' })).toBe('/plugins/assets/p/assets/a%20b.png')
  })

  it('keeps legacy global paths without gameKey and returns empty for invalid refs', () => {
    expect(gamePortraitAssetPath('', { kind: 'upload', asset_id: 'abc' })).toBe('/avatars/abc')
    expect(gamePortraitAssetPath('', { kind: 'generated', asset_id: 'gen1' })).toBe('/generated-images/gen1')
    expect(gamePortraitAssetPath('g1', { kind: 'builtin', id: 'a:0' })).toBe('')
    expect(gamePortraitAssetPath('g1', null)).toBe('')
  })
})

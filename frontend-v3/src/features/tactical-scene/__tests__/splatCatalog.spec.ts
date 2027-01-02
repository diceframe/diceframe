import { describe, expect, it } from 'vitest'
import catalog from '../../../../public/assets/battlemap/manifest.json'
import type { Skin } from '../splatAssets'

const themes = ['cave', 'interior', 'forest', 'swamp', 'riverside', 'field']
const skins = Object.values(catalog.skins) as Skin[]
const surfaces = new Set(Object.keys(catalog.tiles))
const stamps = new Set([...Object.keys(catalog.props), ...Object.keys(catalog.decals)])

describe('battlemap catalog', () => {
  it.each(['fantasy', 'noir', 'wuxia', 'cyberpunk'])('covers every topology exactly once for %s', genre => {
    expect(skins.filter(s => s.genre === genre).map(s => s.theme).sort()).toEqual([...themes].sort())
  })

  it('resolves every layer and dressing set against the correct group', () => {
    for (const s of skins) {
      expect(s.floorSpan).toBeGreaterThanOrEqual(1.6)
      expect(s.floorSpan).toBeLessThanOrEqual(3)
      const { floor, water, rough, wall, door, low, light } = s.bind
      for (const id of [floor, water, rough, wall, s.patch]) expect(surfaces.has(id), id).toBe(true)
      for (const set of [[door, low, light], s.shore, s.lip, s.fringe, s.sets, s.favour]) {
        expect(set.length).toBeGreaterThan(0)
        for (const id of set) expect(stamps.has(id), id).toBe(true)
      }
    }
  })
})

it('rejects duplicate plugin topologies before loading images', async () => {
  const { registerBattlemapManifest } = await import('../splatAssets')
  const manifest = { tiles: {}, props: {}, decals: {}, skins: { a: skins[0], b: skins[0] } }
  await expect(registerBattlemapManifest('custom_rule', manifest, async () => {
    throw new Error('Unexpected asset request')
  })).rejects.toThrow('Invalid battlemap registration')
})

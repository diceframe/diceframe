import { describe, expect, it } from 'vitest'
import {
  generatedBackgroundAssetRef,
  mapBackgroundAssetRef,
  tacticalBackgroundAssetPath,
} from './tacticalBackground'

describe('tacticalBackground', () => {
  it('builds complete map-background refs and resolves game-scoped asset paths', () => {
    const assetId = 'a'.repeat(64)
    const ref = mapBackgroundAssetRef(assetId)
    expect(ref).toEqual({
      asset_id: assetId,
      digest: assetId,
      source_path: `map-backgrounds/${assetId}.webp`,
      mime: 'image/webp',
    })
    expect(tacticalBackgroundAssetPath('web|g|u', ref)).toBe(
      `/games/${encodeURIComponent('web|g|u')}/map-background-asset/${assetId}`,
    )
  })

  it('resolves generated and legacy background paths through the game route', () => {
    const ref = generatedBackgroundAssetRef('gen123')
    expect(ref).toEqual({
      asset_id: 'gen123',
      digest: 'gen123',
      source_path: 'generated-images/gen123.webp',
      mime: 'image/webp',
    })
    expect(tacticalBackgroundAssetPath('g1', ref)).toBe('/games/g1/generated-images/gen123')
    expect(tacticalBackgroundAssetPath('g1', {
      asset_id: 'old',
      source_path: '/api/generated-images/old',
    })).toBe('/games/g1/generated-images/old')
    expect(tacticalBackgroundAssetPath('g1', {
      asset_id: 'legacy',
    })).toBe('/games/g1/generated-images/legacy')
    expect(generatedBackgroundAssetRef('', '')).toBeNull()
  })
})

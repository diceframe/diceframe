import { nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { TacticalSceneProjection } from '@/api/types'
import { useTacticalBoardAssets } from '../useTacticalBoardAssets'
import { tacticalTokenTextureAssetPath } from '../tacticalBackground'

const resolveAuthBlobUrl = vi.fn(async (path: string) => `blob:mock:${path}`)

vi.mock('@/api/sceneImages', async () => {
  const actual = await vi.importActual<typeof import('@/api/sceneImages')>('@/api/sceneImages')
  return {
    ...actual,
    resolveAuthBlobUrl: (path: string) => resolveAuthBlobUrl(path),
  }
})

function token(id: string, texture: unknown, hidden = false) {
  return {
    schema_version: 1,
    kind: 'token',
    canonical_id: id,
    actor_ref: null,
    position: { x: 0, y: 0, elevation: 0, level: 0 },
    size: { width: 1, height: 1 },
    rotation: 0,
    texture,
    display: { name: id },
    disposition: 0,
    hidden,
    locked: false,
  }
}

function sceneWith(tokens: Record<string, unknown>): TacticalSceneProjection {
  return {
    canonical_id: 's1',
    display_name: 'S1',
    background: { asset_id: 'bg1', digest: '', source_path: 'map-backgrounds/bg1.webp', mime: 'image/webp' },
    placeables: { tokens },
  } as unknown as TacticalSceneProjection
}

async function flush() {
  await nextTick()
  await new Promise(resolve => setTimeout(resolve, 0))
}

describe('useTacticalBoardAssets + tacticalTokenTextureAssetPath', () => {
  afterEach(() => {
    resolveAuthBlobUrl.mockReset()
    resolveAuthBlobUrl.mockImplementation(async (path: string) => `blob:mock:${path}`)
  })

  it('maps avatar, map-background and generated texture refs to game-scoped routes', () => {
    expect(tacticalTokenTextureAssetPath('g1', { asset_id: 'av1', source_path: 'avatars/av1' })).toBe('/games/g1/avatars/av1')
    expect(tacticalTokenTextureAssetPath('g1', { asset_id: 'mb1', source_path: 'map-backgrounds/mb1.webp' })).toBe('/games/g1/map-background-asset/mb1')
    expect(tacticalTokenTextureAssetPath('g1', { asset_id: 'gen1', source_path: 'generated-images/gen1' })).toBe('/games/g1/generated-images/gen1')
    expect(tacticalTokenTextureAssetPath('g1', null)).toBe('')
  })

  it('loads token portrait blobs from game-scoped paths and omits tokens without texture', async () => {
    const { tokenPortraits, resolvedBgUrl } = useTacticalBoardAssets(
      () => sceneWith({
        t1: token('t1', { asset_id: 'av1', source_path: 'avatars/av1' }),
        t2: token('t2', null),
      }),
      () => 'g1',
    )
    await flush()
    expect(tokenPortraits.value.t1).toBe('blob:mock:/games/g1/avatars/av1')
    expect('t2' in tokenPortraits.value).toBe(false)
    expect(resolvedBgUrl.value).toBe('blob:mock:/games/g1/map-background-asset/bg1')
  })

  it('keeps no portrait entry when texture blob cannot be loaded', async () => {
    resolveAuthBlobUrl.mockImplementation(async (path: string) => {
      if (path.includes('/avatars/av9')) throw new Error('denied')
      return `blob:mock:${path}`
    })
    const { tokenPortraits } = useTacticalBoardAssets(
      () => sceneWith({ t9: token('t9', { asset_id: 'av9', source_path: 'avatars/av9' }) }),
      () => 'g1',
    )
    await flush()
    expect('t9' in tokenPortraits.value).toBe(false)
  })
})

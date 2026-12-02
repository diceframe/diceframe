import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import TacticalSceneView from '../src/features/tactical-scene/TacticalSceneView.vue'
import * as client from '../src/api/client'
import type { TacticalSceneSeatProjection } from '../src/api/tacticalScene'

function blankScene(canonicalId: string, displayName: string): TacticalSceneSeatProjection {
  return {
    schema_version: 1,
    kind: 'scene',
    canonical_id: canonicalId,
    display_name: displayName,
    navigation_name: '',
    sort: 0,
    background: null,
    foreground: null,
    thumbnail: null,
    dimensions: { width: 1600, height: 1200, padding: 0, offset_x: 0, offset_y: 0, initial_view: { x: 0, y: 0, zoom: 1 } },
    grid: { type: 'square', size: 100, scale: 1, units: 'ft', color: '#6c8a9e', alpha: 0.25, distance: 5 },
    environment: { darkness: 0, global_illumination: false, fog: { exploration: false, reset_policy: '' }, weather: '' },
    levels: [],
    revision: 1,
    placeables: { tokens: {}, walls: {}, lights: {} },
  }
}

describe('PR-6 Tactical Scene Quick Battle, Player/GM separation, and missing-bg guide', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
  })

  async function mountFor(apiMock: ReturnType<typeof vi.fn>, query: Record<string, string> = { game: 'g1' }) {
    vi.spyOn(client, 'api').mockImplementation(apiMock as typeof client.api)
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/tactical-scene', name: 'tactical-scene', component: TacticalSceneView },
        { path: '/play', name: 'play', component: { template: '<div />' } },
      ],
    })
    await router.push({ name: 'tactical-scene', query })
    await router.isReady()
    const wrapper = mount(TacticalSceneView, { global: { plugins: [i18n, router] } })
    await flushPromises()
    return wrapper
  }

  it('lets GM spawn a quick battle scene in one click and displays missing-background guidance', async () => {
    localStorage.setItem('trpg_access_token', 'owner-token')
    i18n.global.locale.value = 'zh-CN'
    let created = false
    const apiMock = vi.fn((path: string, init?: RequestInit) => {
      if (path === '/games') return Promise.resolve({ games: [{ game_key: 'g1', world_name: '林间小径', gm_uid: 'gm-1' }] })
      if (path === '/games/g1/tactical-scenes/quick-battle' && init?.method === 'POST') {
        created = true
        return Promise.resolve({ ok: true, scene_id: 'quick.1', revision: 2, token_count: 3, has_background: false, scene: blankScene('quick.1', '林间小径') })
      }
      if (path === '/games/g1/tactical-scenes') {
        return Promise.resolve({
          ok: true,
          scenes: created ? [blankScene('quick.1', '林间小径')] : [],
          active_scene_ref: created ? 'quick.1' : null,
          revision: created ? 2 : 0,
        })
      }
      if (path === '/games/g1/tactical-scenes/quick.1') {
        return Promise.resolve({ ok: true, scene_id: 'quick.1', scene: blankScene('quick.1', '林间小径'), active_scene_ref: 'quick.1', revision: 2 })
      }
      return Promise.reject(new Error(`unexpected ${path}`))
    })

    const wrapper = await mountFor(apiMock)
    expect(wrapper.find('[data-testid="tactical-quick-battle"]').exists()).toBe(true)
    await wrapper.get('[data-testid="tactical-empty-quick-battle"]').trigger('click')
    await flushPromises()

    expect(apiMock).toHaveBeenCalledWith('/games/g1/tactical-scenes/quick-battle', expect.objectContaining({ method: 'POST' }))
    expect(wrapper.find('[data-testid="tactical-missing-bg-guide"]').exists()).toBe(true)
  })

  it('hides GM quick-battle, import, and missing-background controls from non-GM players', async () => {
    localStorage.setItem('trpg_access_token', 'owner-token')
    const apiMock = vi.fn((path: string) => {
      if (path === '/games') return Promise.resolve({ games: [{ game_key: 'g1', world_name: '林间小径', gm_uid: 'gm-1' }] })
      if (path === '/games/g1/tactical-scenes') {
        return Promise.resolve({ ok: true, scenes: [blankScene('quick.1', '林间小径')], active_scene_ref: 'quick.1', revision: 2 })
      }
      if (path === '/games/g1/tactical-scenes/quick.1') {
        return Promise.resolve({ ok: true, scene_id: 'quick.1', scene: blankScene('quick.1', '林间小径'), active_scene_ref: 'quick.1', revision: 2 })
      }
      return Promise.reject(new Error(`unexpected ${path}`))
    })

    const wrapper = await mountFor(apiMock, { game: 'g1', user: 'player-2' })
    expect(wrapper.find('[data-testid="tactical-quick-battle"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="tactical-import-open"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="tactical-missing-bg-guide"]').exists()).toBe(false)
  })
})

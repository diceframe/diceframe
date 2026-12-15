import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createRouter, createMemoryHistory } from 'vue-router'
import { i18n } from '@/i18n'
import { resolveSceneAssetEndpoint } from '@/features/tactical-scene/useSceneAssetUrl'
import BoardBackground from '@/features/tactical-scene/BoardBackground.vue'
import EncounterPrep from '@/features/rulesets/dnd2024/combat/EncounterPrep.vue'
import GameSidebar from '@/components/GameSidebar.vue'
import ScenePanel from '@/features/play/surface/ScenePanel.vue'
import type { TacticalSceneProjection } from '@/api/tacticalScene'

const apiBlobMock = vi.fn()
const fetchActiveTacticalSceneMock = vi.fn()
const fetchTacticalScenesMock = vi.fn()
const prepareEncounterMapMock = vi.fn()

const toastWarningMock = vi.hoisted(() => vi.fn())

vi.mock('@/composables/useToast', () => ({
  useToast: () => ({
    success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: toastWarningMock,
  }),
}))

vi.mock('@/api/client', async () => {
  const actual = await vi.importActual<typeof import('@/api/client')>('@/api/client')
  return {
    ...actual,
    apiBlob: (...args: unknown[]) => apiBlobMock(...args),
  }
})

vi.mock('@/api/tacticalScene', async () => {
  const actual = await vi.importActual<typeof import('@/api/tacticalScene')>('@/api/tacticalScene')
  return {
    ...actual,
    fetchActiveTacticalScene: (...args: unknown[]) => fetchActiveTacticalSceneMock(...args),
    fetchTacticalScenes: (...args: unknown[]) => fetchTacticalScenesMock(...args),
    prepareEncounterMap: (...args: unknown[]) => prepareEncounterMapMock(...args),
  }
})

function makeRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'overview', component: { template: '<div />' } },
      { path: '/play', name: 'play', component: { template: '<div />' } },
      { path: '/tactical-scene', name: 'tactical-scene', component: { template: '<div />' } },
      { path: '/dnd5e-import', name: 'dnd5e-import', component: { template: '<div />' } },
    ],
  })
}

function squareScene(): TacticalSceneProjection {
  return {
    schema_version: 1,
    kind: 'scene',
    canonical_id: 'scene_tavern',
    display_name: 'Red Tavern',
    navigation_name: 'Red Tavern',
    sort: 0,
    background: {
      asset_id: 'abc123',
      digest: 'abc123',
      source_path: 'map-backgrounds/abc123.webp',
      mime: 'image/webp',
    },
    foreground: null,
    thumbnail: null,
    dimensions: {
      width: 1600,
      height: 1200,
      padding: 0,
      offset_x: 0,
      offset_y: 0,
      initial_view: { x: 0, y: 0, zoom: 1 },
    },
    grid: { type: 'square', size: 100, scale: 1, units: 'ft', color: '#000', alpha: 0.25, distance: 5 },
    environment: { darkness: 0, global_illumination: true, fog: { exploration: false, reset_policy: '' }, weather: '' },
    placeables: {
      tokens: {
        tok_1: {
          canonical_id: 'tok_1',
          actor_ref: { source_kind: 'diceframe', source_id: '', kind: 'player', id: 'p1', digest: '' },
          position: { x: 100, y: 100, elevation: 0, level: 0 },
          size: { width: 1, height: 1 },
          rotation: 0,
          texture: null,
          alpha: 1,
          display: {},
          disposition: 1,
          bars: {},
          locked: false,
        },
      },
      walls: {},
      lights: {},
    },
    levels: [],
    revision: 2,
  }
}

describe('tactical scene UX integration', () => {
  beforeEach(() => {
    apiBlobMock.mockReset()
    fetchActiveTacticalSceneMock.mockReset()
    fetchTacticalScenesMock.mockReset()
  })

  it('resolves DiceFrame upload and generated image paths to authenticated endpoints', () => {
    expect(resolveSceneAssetEndpoint('map-backgrounds/deadbeef.webp', 'g-1'))
      .toBe('/games/g-1/map-background-asset/deadbeef')
    expect(resolveSceneAssetEndpoint('generated-images/img42.webp'))
      .toBe('/generated-images/img42')
    expect(resolveSceneAssetEndpoint('/api/games/g-1/map-background-asset/deadbeef'))
      .toBe('/games/g-1/map-background-asset/deadbeef')
    expect(resolveSceneAssetEndpoint('worlds/foo/bar.webp', 'g-1')).toBeNull()
  })

  it('loads map-backgrounds via apiBlob in BoardBackground and revokes on unmount', async () => {
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-bg')
    const revokeUrl = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    apiBlobMock.mockResolvedValue({ blob: async () => new Blob(['img'], { type: 'image/webp' }) })

    const wrapper = mount({
      components: { BoardBackground },
      template: '<svg><BoardBackground :background="bg" :rect="rect" game-key="g-1" /></svg>',
      data: () => ({
        bg: squareScene().background,
        rect: { x: 0, y: 0, width: 1600, height: 1200 },
      }),
    }, { global: { plugins: [i18n] } })
    await flushPromises()

    expect(apiBlobMock).toHaveBeenCalledWith('/games/g-1/map-background-asset/abc123')
    expect(wrapper.find('[data-testid="board-background-image"]').attributes('href')).toBe('blob:mock-bg')

    wrapper.unmount()
    expect(revokeUrl).toHaveBeenCalledWith('blob:mock-bg')
    createUrl.mockRestore()
    revokeUrl.mockRestore()
  })

  it('lets GM start a 2D grid combat from EncounterPrep when an active square scene is ready', async () => {
    fetchActiveTacticalSceneMock.mockResolvedValue({
      ok: true,
      scene_id: 'scene_tavern',
      scene: squareScene(),
      active_scene_ref: 'scene_tavern',
      revision: 2,
    })
    const submit = vi.fn().mockResolvedValue(true)
    const router = makeRouter()

    const wrapper = mount(EncounterPrep, {
      props: {
        gameKey: 'g-1',
        actorId: 'gm1',
        isGm: true,
        busy: false,
        submit,
        data: {
          ok: true,
          gameplay: {
            state_version: 3,
            combat: { status: 'idle' },
            encounter_access: { mode: 'sandbox' },
            encounter_presets: [
              { id: 'preset_goblin', name: 'Goblin Ambush', difficulty: 'easy', description: 'Goblins', enemies: [{ id: 'enemy:g1', name: 'Goblin' }] },
            ],
          },
          available_actions: [{ type: 'combat.start' }],
        } as never,
      },
      global: { plugins: [i18n, router] },
    })
    await flushPromises()

    await wrapper.find('.manual-encounter-toggle').trigger('click')
    const checkbox = wrapper.find('[data-testid="encounter-grid-checkbox"]')
    expect((checkbox.element as HTMLInputElement).disabled).toBe(false)
    await checkbox.setValue(true)
    await wrapper.find('button.combat-primary').trigger('click')

    expect(submit).toHaveBeenCalledWith(expect.objectContaining({
      type: 'combat.start',
      position_mode: 'grid',
      encounter_preset_id: 'preset_goblin',
    }))
  })

  // 叙事遇战：地图是第二步，且失败不阻塞开战（任务书 §6.6）。这两条用例把
  // 两个方向都钉住——准备成功时 board 由 scene_ref 指出（不依赖 active），
  // 准备失败时连 position_mode 一起省掉，退回 theater。
  const pendingEncounter = {
    ok: true,
    gameplay: {
      state_version: 4,
      combat: { status: 'idle' },
      encounter_access: { mode: 'sandbox' },
      encounter_request: {
        status: 'pending',
        terrain: 'forest',
        encounter_instance_id: 'random:120:0:forest_wolves',
        enemies: [{ id: 'enemy:wolf1', name: 'Wolf' }],
        readiness: { all_ready: true },
      },
    },
    available_actions: [{ type: 'combat.start' }],
  } as never

  it('starts on the prepared map even though no scene is active', async () => {
    fetchActiveTacticalSceneMock.mockResolvedValue(null)
    prepareEncounterMapMock.mockResolvedValue({
      ok: true,
      scene_id: 'wild.forest.c0ffee01',
      variant: 'forest_clearing',
      token_count: 2,
      activated: false,
      idempotent: false,
      scene: squareScene(),
    })
    const submit = vi.fn().mockResolvedValue(true)

    const wrapper = mount(EncounterPrep, {
      props: {
        gameKey: 'g-1', actorId: 'gm1', isGm: true, busy: false, submit,
        data: pendingEncounter,
      },
      global: { plugins: [i18n, makeRouter()] },
    })
    await flushPromises()

    await wrapper.find('.wilderness-bridge button').trigger('click')
    await flushPromises()

    expect(prepareEncounterMapMock).toHaveBeenCalledWith('g-1')
    expect(submit).toHaveBeenCalledWith(expect.objectContaining({
      type: 'combat.start',
      scene_ref: 'wild.forest.c0ffee01',
      position_mode: 'grid',
    }))
  })

  it('still starts the fight on the theater board when no map can be built', async () => {
    fetchActiveTacticalSceneMock.mockResolvedValue(null)
    prepareEncounterMapMock.mockRejectedValue(new Error('该地形尚未提供战术地图，将使用战术面板'))
    toastWarningMock.mockClear()
    const submit = vi.fn().mockResolvedValue(true)

    const wrapper = mount(EncounterPrep, {
      props: {
        gameKey: 'g-1', actorId: 'gm1', isGm: true, busy: false, submit,
        data: pendingEncounter,
      },
      global: { plugins: [i18n, makeRouter()] },
    })
    await flushPromises()

    await wrapper.find('.wilderness-bridge button').trigger('click')
    await flushPromises()

    const payload = submit.mock.calls[0][0] as Record<string, unknown>
    expect(payload.type).toBe('combat.start')
    expect(payload.scene_ref).toBeUndefined()
    expect(payload.position_mode).toBeUndefined()
    // 提示走 toast：确认之后面板会被战斗状态隐藏，写在面板里的字会跟着消失。
    expect(toastWarningMock).toHaveBeenCalledWith('该地形尚未提供战术地图，将使用战术面板')
  })

  it('routes the GameSidebar map drawer through the single scene panel entry', async () => {    const router = makeRouter()
    const wrapper = mount(GameSidebar, {
      props: {
        detail: { game_key: 'g-42', state: 'active_action', scene: 'Tavern' } as never,
        privateMessages: [],
      },
      global: {
        plugins: [i18n, router],
        stubs: { CharacterPanel: true, MapGraph: true },
      },
    })
    const entry = wrapper.get('[data-testid="sidebar-open-scene-panel"]')
    await entry.trigger('click')
    expect(wrapper.emitted('open-map')).toHaveLength(1)
    expect(wrapper.find('[data-testid="sidebar-open-tactical-scene"]').exists()).toBe(false)
  })

  it('lists tactical scenes and opens them in the play stage from the unified scene panel', async () => {
    fetchTacticalScenesMock.mockResolvedValue({ ok: true, scenes: [squareScene()], active_scene_ref: 'scene_tavern', revision: 1 })
    const router = makeRouter()
    const wrapper = mount(ScenePanel, {
      props: { gameKey: 'g-42', isGm: true },
      global: { plugins: [i18n, router], stubs: { Teleport: true, MapGraph: true, SceneImageBlock: true } },
    })
    await wrapper.get('[data-testid="scene-tab-tactical"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Red Tavern')
    await wrapper.get('[data-testid="scene-panel-open-board"]').trigger('click')
    expect(wrapper.emitted('open-board')).toEqual([['scene_tavern']])
    expect(wrapper.get('.scene-panel-manage').attributes('href')).toContain('/tactical-scene?game=g-42')
  })
})

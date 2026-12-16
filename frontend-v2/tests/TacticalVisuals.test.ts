import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import * as client from '../src/api/client'
import Board from '../src/features/tactical-scene/Board.vue'
import SceneEditor from '../src/features/tactical-scene/SceneEditor.vue'
import GridBoard from '../src/features/rulesets/dnd2024/combat/hud/GridBoard.vue'
import { columnLabel, hexGridPath, hpBarColor, lightConePath } from '../src/features/tactical-scene/boardVisuals'
import type { TacticalSceneDocument, TacticalSceneSeatProjection } from '../src/api/tacticalScene'
import type { BattleToken } from '../src/features/rulesets/dnd2024/combat/hud/battleView'

function seatScene(over: Partial<TacticalSceneSeatProjection> = {}): TacticalSceneSeatProjection {
  return {
    schema_version: 1,
    kind: 'scene',
    canonical_id: 'scene-vis',
    display_name: 'Crypt',
    navigation_name: '',
    sort: 0,
    background: null,
    foreground: null,
    thumbnail: null,
    dimensions: { width: 1000, height: 800, padding: 0, offset_x: 0, offset_y: 0, initial_view: { x: 500, y: 400, zoom: 1 } },
    grid: { type: 'square', size: 100, scale: 1, units: 'ft', color: '', alpha: 0.25, distance: 5 },
    environment: { darkness: 0.65, global_illumination: false, fog: { exploration: false, reset_policy: '' }, weather: '' },
    levels: [],
    revision: 1,
    placeables: {
      tokens: {},
      walls: {
        'door-locked': {
          canonical_id: 'door-locked',
          endpoints: { x0: 200, y0: 100, x1: 200, y1: 300 },
          direction: 0,
          door: 1,
          door_state: 2,
          restrictions: { move: 1, sight: 1, sound: 1, light: 1 },
        },
      },
      lights: {
        'cone-1': {
          canonical_id: 'cone-1',
          position: { x: 400, y: 400 },
          rotation: 45,
          elevation: 0,
          radius: { dim: 260, bright: 120 },
          color: '#ffb357',
          intensity: 0.8,
          angle: 90,
        },
      },
    },
    ...over,
  }
}

function gmDoc(): TacticalSceneDocument {
  return {
    ...seatScene({ environment: { darkness: 0, global_illumination: false, fog: { exploration: false, reset_policy: '' }, weather: '' } }),
    source_ref: null,
    external_ids: {},
    ownership: {},
    flags: {},
    extensions: {},
    provenance: {},
    placeables: { tokens: {}, tiles: {}, walls: {}, lights: {}, sounds: {}, notes: {}, drawings: {}, templates: {}, regions: {} },
  }
}

afterEach(() => {
  vi.restoreAllMocks()
  i18n.global.locale.value = 'en'
})

describe('tactical board visual helpers', () => {
  it('formats spreadsheet-style column labels and health bar colors', () => {
    expect(columnLabel(0)).toBe('A')
    expect(columnLabel(25)).toBe('Z')
    expect(columnLabel(26)).toBe('AA')
    expect(hpBarColor(0.8)).toBe('#66d18a')
    expect(hpBarColor(0.4)).toBe('#e5b357')
    expect(hpBarColor(0.1)).toBe('#e66b5e')
  })

  it('builds hex grid and directional light cone paths', () => {
    const hex = hexGridPath({ x: 0, y: 0, width: 400, height: 300 }, { x: 0, y: 0 }, 100)
    expect(hex.length).toBeGreaterThan(0)
    expect(hex).toContain('Z')

    const cone = lightConePath(100, 100, 120, 0, 90)
    expect(cone).toContain('M100 100L')
    expect(cone).toContain('A120.00 120.00 0 0 1')
  })
})

describe('TacticalBoard upgraded visual layers & ruler', () => {
  it('renders darkness shroud, directional light cone, locked door badge and hex grid path', () => {
    i18n.global.locale.value = 'en'
    const wrapper = mount(Board, {
      global: { plugins: [i18n] },
      props: { scene: seatScene({ grid: { type: 'hex', size: 100, scale: 1, units: 'ft', color: '', alpha: 0.25, distance: 5 } }) },
    })
    expect(wrapper.find('.board-darkness-overlay').exists()).toBe(true)
    expect(wrapper.find('.board-door-badge.is-locked').exists()).toBe(true)
    expect(wrapper.find('.board-grid-hex').exists()).toBe(true)
    expect(wrapper.find('[data-testid="board-light"]').attributes('clip-path')).toContain('url(#')
  })

  it('measures distance with the interactive tactical ruler tool', async () => {
    i18n.global.locale.value = 'en'
    const wrapper = mount(Board, { global: { plugins: [i18n] }, props: { scene: seatScene() } })
    const svg = wrapper.get('[data-testid="tactical-board-svg"]')
    const element = svg.element as SVGSVGElement
    element.getBoundingClientRect = () => ({
      x: 0, y: 0, left: 0, top: 0, right: 1000, bottom: 800, width: 1000, height: 800, toJSON: () => ({}),
    } as DOMRect)

    await wrapper.get('[data-testid="board-ruler-toggle"]').trigger('click')
    element.dispatchEvent(new PointerEvent('pointerdown', { pointerId: 1, clientX: 200, clientY: 200, bubbles: true }))
    element.dispatchEvent(new PointerEvent('pointermove', { pointerId: 1, clientX: 500, clientY: 200, bubbles: true }))
    await nextTick()

    const overlay = wrapper.get('[data-testid="board-ruler-overlay"]')
    expect(overlay.text()).toContain('ft')
  })
})

describe('SceneEditor light placement tool', () => {
  it('places a light source when clicking the board with the light tool', async () => {
    i18n.global.locale.value = 'en'
    vi.spyOn(client, 'api').mockResolvedValue({ ok: true, scene_id: 'scene-vis', scene: gmDoc(), active_scene_ref: null, revision: 1 } as never)
    const wrapper = mount(SceneEditor, { props: { gameKey: 'g', sceneId: 'scene-vis' }, global: { plugins: [i18n] } })
    await flushPromises()
    const svg = wrapper.get('[data-testid="editor-board-svg"]').element as SVGSVGElement
    svg.getBoundingClientRect = () => ({
      x: 0, y: 0, left: 0, top: 0, right: 1000, bottom: 800, width: 1000, height: 800, toJSON: () => ({}),
    } as DOMRect)

    await wrapper.get('[data-testid="editor-tool-light"]').trigger('click')
    svg.dispatchEvent(new PointerEvent('pointerdown', { pointerId: 1, clientX: 500, clientY: 400, bubbles: true }))
    svg.dispatchEvent(new PointerEvent('pointerup', { pointerId: 1, clientX: 500, clientY: 400, bubbles: true }))
    await nextTick()

    expect(wrapper.findAll('[data-testid="editor-light"]')).toHaveLength(1)
  })
})

describe('GridBoard camera zoom and move preview', () => {
  it('zooms in, resets viewBox, and renders a move distance preview for the selected cell', async () => {
    const tokens: BattleToken[] = [
      {
        id: 'player:a', name: 'Ayla', side: 'ally', hp: 18, maxHp: 20, hpRatio: 0.9, armorClass: 16,
        tempHp: 0,
        conditions: ['blessed'], coord: { x: 1, y: 1 }, footprint: { w: 1, h: 1 }, zoneIds: [],
        isCurrent: true, isDefeated: false, isDying: false, isOwn: true,
      },
    ]
    const wrapper = mount(GridBoard, {
      global: { plugins: [i18n] },
      props: {
        board: { id: 'scene:test', width: 10, height: 10, cell_size: 5, distance_metric: 'dnd2024', walls: [] },
        tokens,
        movementRemaining: 30,
        targetId: '',
        selectableIds: ['player:a'],
        selectedCell: { x: 4, y: 1 },
        reachable: new Set(['4,1']),
        canMove: true,
        labels: { hp: 'HP', feet: 'ft', position: 'Pos', condition: k => k, selectTarget: n => n },
      },
    })

    expect(wrapper.get('svg').attributes('viewBox')).toBe('0 0 400 400')
    expect(wrapper.get('[data-testid="grid-move-preview"]').text()).toContain('15 ft')

    await wrapper.get('[data-testid="grid-zoom-in"]').trigger('click')
    expect(wrapper.get('svg').attributes('viewBox')).not.toBe('0 0 400 400')

    await wrapper.get('[data-testid="grid-reset-view"]').trigger('click')
    expect(wrapper.get('svg').attributes('viewBox')).toBe('0 0 400 400')
  })
})

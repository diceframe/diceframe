import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const apiMocks = vi.hoisted(() => ({
  updateTacticalPlaceable: vi.fn(),
  deleteTacticalPlaceable: vi.fn(),
  convertMapBackgroundToTacticalScene: vi.fn(),
  tacticalScenes: vi.fn(),
  tacticalSceneDetail: vi.fn(),
  gamesList: vi.fn(),
}))

vi.mock('@/api/modules/catalog', () => ({
  catalogApi: {
    updateTacticalPlaceable: apiMocks.updateTacticalPlaceable,
    deleteTacticalPlaceable: apiMocks.deleteTacticalPlaceable,
    convertMapBackgroundToTacticalScene: apiMocks.convertMapBackgroundToTacticalScene,
    tacticalScenes: apiMocks.tacticalScenes,
    tacticalSceneDetail: apiMocks.tacticalSceneDetail,
  },
}))

vi.mock('@/api/endpoints', () => ({
  gamesApi: {
    list: apiMocks.gamesList,
  },
}))

vi.mock('vue-router', () => ({
  useRoute: () => ({ query: { game: 'g1' } }),
  useRouter: () => ({ push: vi.fn() }),
  RouterLink: { template: '<a><slot /></a>' },
}))

import TacticalBoardPanel from '../TacticalBoardPanel.vue'
import TacticalSceneEditorPage from '@/features/tactical-scene/TacticalSceneEditorPage.vue'
import { i18n, useAppLocale } from '@/lib/i18n'
import type { TacticalSceneProjection } from '@/api/types'

function makeScene(): TacticalSceneProjection {
  return {
    canonical_id: 'scene-1',
    display_name: 'Tavern',
    dimensions: { width: 1000, height: 800, offset_x: 0, offset_y: 0 },
    grid: { type: 'square', size: 100, distance: 5 },
    placeables: {
      tokens: {
        t1: { canonical_id: 't1', display: { name: 'Hero' }, position: { x: 100, y: 100 }, size: { width: 1, height: 1 } },
      },
      walls: {
        w1: { canonical_id: 'w1', endpoints: { x0: 0, y0: 0, x1: 100, y1: 0 }, door: 1, door_state: 0 },
      },
      lights: {
        l1: { canonical_id: 'l1', position: { x: 200, y: 200 }, radius: { dim: 30, bright: 15 }, color: '#ffd27f' },
      },
    },
  } as unknown as TacticalSceneProjection
}

describe('TacticalBoardPanel revision & GM gating', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    useAppLocale().locale.value = 'en'
    apiMocks.updateTacticalPlaceable.mockReset().mockResolvedValue({ ok: true, revision: 8 })
    apiMocks.deleteTacticalPlaceable.mockReset().mockResolvedValue({ ok: true, revision: 8 })
    apiMocks.convertMapBackgroundToTacticalScene.mockReset()
    apiMocks.tacticalScenes.mockReset().mockResolvedValue({ scenes: [makeScene()], active_scene_ref: 'scene-1', revision: 7 })
    apiMocks.tacticalSceneDetail.mockReset().mockResolvedValue({ scene: makeScene(), revision: 7 })
    apiMocks.gamesList.mockReset().mockResolvedValue({ games: [{ game_key: 'g1', world_name: 'Test', gm_uid: 'gm1' }] })
  })

  it('forwards integer revision on GM door toggle and blocks GM-only write controls for players', async () => {
    const gmWrapper = mount(TacticalBoardPanel, {
      props: {
        scene: makeScene(),
        scenes: [makeScene()],
        gameKey: 'g1',
        revision: 7,
        isGm: true,
        activeUserId: 'gm1',
      },
      global: {
        plugins: [i18n],
        stubs: {
          TacticalBackdropButton: true,
          TacticalAiBackdropButton: true,
          TacticalSceneProposalButton: true,
          TacticalImportModal: true,
          CreateSceneDialog: true,
          TokenBindDialog: true,
        },
      },
    })
    const { t } = useAppLocale()
    expect(gmWrapper.find(`button[title="${t('tacticalEditMode')}"]`).exists()).toBe(true)
    expect(gmWrapper.find(`button[title="${t('addToken')}"]`).exists()).toBe(true)

    const canvas = gmWrapper.findComponent({ name: 'TacticalBoardCanvas' })
    canvas.vm.$emit('door-toggle', 'w1', 0)
    await flushPromises()
    expect(apiMocks.updateTacticalPlaceable).toHaveBeenCalledWith(
      'g1', 'scene-1', 'walls', 'w1', expect.objectContaining({ door_state: 1 }), 7,
    )
    gmWrapper.unmount()

    const playerWrapper = mount(TacticalBoardPanel, {
      props: {
        scene: makeScene(),
        scenes: [makeScene()],
        gameKey: 'g1',
        revision: 7,
        isGm: false,
        activeUserId: 'p1',
      },
      global: {
        plugins: [i18n],
        stubs: {
          TacticalBackdropButton: true,
          TacticalAiBackdropButton: true,
          TacticalSceneProposalButton: true,
          TacticalImportModal: true,
          CreateSceneDialog: true,
          TokenBindDialog: true,
        },
      },
    })
    expect(playerWrapper.find(`button[title="${t('tacticalEditMode')}"]`).exists()).toBe(false)
    expect(playerWrapper.find(`button[title="${t('addToken')}"]`).exists()).toBe(false)
    expect(playerWrapper.find(`button[title="${t('tacticalCreateSceneTitle')}"]`).exists()).toBe(false)
    expect(playerWrapper.find(`button[title="${t('importScene')}"]`).exists()).toBe(false)
    expect(playerWrapper.find(`button[title="${t('delete')}"]`).exists()).toBe(false)

    apiMocks.updateTacticalPlaceable.mockClear()
    const playerCanvas = playerWrapper.findComponent({ name: 'TacticalBoardCanvas' })
    playerCanvas.vm.$emit('door-toggle', 'w1', 0)
    await flushPromises()
    expect(apiMocks.updateTacticalPlaceable).not.toHaveBeenCalled()
    playerWrapper.unmount()
  })

  it('passes isGm=true and gm activeUserId from TacticalSceneEditorPage to TacticalBoardPanel', async () => {
    const wrapper = mount(TacticalSceneEditorPage, {
      global: {
        plugins: [i18n],
        stubs: {
          DfPageShell: { template: '<div><slot name="actions" /><slot /></div>' },
          TacticalBoardPanel: {
            name: 'TacticalBoardPanel',
            props: { isGm: Boolean, activeUserId: String, revision: Number },
            template: '<div data-testid="board-stub" />',
          },
          TacticalImportModal: true,
          CreateSceneDialog: true,
          TokenBindDialog: true,
        },
      },
    })
    await flushPromises()
    const board = wrapper.findComponent({ name: 'TacticalBoardPanel' })
    expect(board.props('isGm')).toBe(true)
    expect(board.props('activeUserId')).toBe('gm1')
    expect(board.props('revision')).toBe(7)
    wrapper.unmount()
  })
})

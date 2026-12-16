import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import type { MapData } from '../src/api/types'

/**
 * 旅程挂在场景面板里，不挂在地图面板里。
 *
 * 出发属于「我现在在哪、接下来去哪」，那是场景面板本来就回答的问题；
 * 地图是看世界的地方。这里的断言只落两件事：位置对了，以及地图不参与
 * 旅程时它不占位。
 */
const mocks = vi.hoisted(() => ({
  travelOptions: vi.fn(),
  requestTravel: vi.fn(),
  decideTravel: vi.fn(),
  resumeTravel: vi.fn(),
  revokeScene: vi.fn(),
  replaceScene: vi.fn(),
}))

vi.mock('../src/api/travel', () => mocks)
vi.mock('../src/api/client', () => ({
  errorMessage: (cause: unknown) => String(cause),
}))
vi.mock('../src/composables/useToast', () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}))

import ScenePanel from '../src/features/play/surface/ScenePanel.vue'

const MAP: MapData = {
  locations: [
    { id: 'pier', name: '码头' },
    { id: 'beacon', name: '灯塔' },
  ],
  current_location_id: 'pier',
}

function makeRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:rest(.*)*', component: { template: '<div />' } }],
  })
}

function mountPanel(map: MapData | null, extra: Record<string, unknown> = {}) {
  return mount(ScenePanel, {
    props: { gameKey: 'g1', map, isGm: false, ...extra },
    global: {
      plugins: [i18n, makeRouter()],
      stubs: { Teleport: true, MapGraph: true, SceneImageBlock: true },
    },
  })
}

function options(overrides: Record<string, unknown> = {}) {
  return {
    ok: true,
    origin: 'pier',
    transports: ['foot'],
    paces: ['normal'],
    destinations: [
      {
        ref: 'beacon', miles: 3, minutes: 60, segments: 1,
        surfaces: ['road'], route: ['pier', 'beacon'], marker: '',
      },
    ],
    unreachable: [],
    request: null,
    ...overrides,
  }
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  mocks.travelOptions.mockReset()
  mocks.travelOptions.mockResolvedValue(options())
})

describe('ScenePanel 里的旅程', () => {
  it('在地点页签里，队伍随时能出发', async () => {
    const wrapper = mountPanel(MAP)
    await flushPromises()

    const locations = wrapper.get('[role="tabpanel"]')
    expect(locations.find('.travel-panel').exists()).toBe(true)
    expect(locations.text()).toContain('从 码头 出发')
    expect(mocks.travelOptions).toHaveBeenCalledWith('g1', { transport: 'foot', pace: 'normal' })
  })

  it('地图不参与旅程时不占位，也不留一句无用的说明', async () => {
    mocks.travelOptions.mockResolvedValue({ ok: false, code: 'travel_unavailable', destinations: [], unreachable: [] })

    const wrapper = mountPanel(MAP)
    await flushPromises()

    expect(wrapper.find('.travel-panel').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('这张地图暂不参与旅程')
  })

  it('没有地点数据时不去问服务端', async () => {
    mountPanel({ locations: [] } as unknown as MapData)
    await flushPromises()

    expect(mocks.travelOptions).not.toHaveBeenCalled()
  })

  it('有开放场景时，卡片排在地点页签的旅程之前', async () => {
    const wrapper = mountPanel(MAP, {
      isGm: true,
      scene: {
        occurrence_id: 'random:0:0:wolf_carcass', source: 'random:wolf_carcass', id: 'wolf_carcass',
        premise: 'A carcass has dragged them out of the treeline.', status: 'open',
        present: [{ creature_id: 'wolf', count: 2, name: 'Wolf' }],
        at_ref: 'beacon', at: 150, remaining_minutes: 150, destination: 'mill',
      },
    })
    await flushPromises()

    const pane = wrapper.get('[role="tabpanel"]')
    const card = pane.find('[data-testid="scene-card"]')
    expect(card.exists()).toBe(true)
    expect(card.text()).toContain('A carcass has dragged them out of the treeline.')
    // 卡片在旅程面板之前：队伍先读眼前这一场，再选去哪。
    expect(pane.html().indexOf('scene-card')).toBeLessThan(pane.html().indexOf('travel-panel'))
  })

  it('没有开放场景时不渲染卡片', async () => {
    const wrapper = mountPanel(MAP)
    await flushPromises()

    expect(wrapper.find('[data-testid="scene-card"]').exists()).toBe(false)
  })

  it('卡片里的继续旅行冒泡成 scene-resumed 事件', async () => {
    mocks.resumeTravel.mockResolvedValue({ ok: true })
    const wrapper = mountPanel(MAP, {
      isGm: true,
      scene: {
        occurrence_id: 'random:0:0:wolf_carcass', source: 'random:wolf_carcass', id: 'wolf_carcass',
        premise: 'A carcass has dragged them out of the treeline.', status: 'open',
        present: [{ creature_id: 'wolf', count: 2, name: 'Wolf' }],
        at_ref: 'beacon', at: 150, remaining_minutes: 150, destination: 'mill',
      },
    })
    await flushPromises()

    await wrapper.get('[data-testid="scene-card-resume"]').trigger('click')
    await flushPromises()

    expect(mocks.resumeTravel).toHaveBeenCalledWith('g1', {})
    expect(wrapper.emitted('scene-resumed')).toBeTruthy()
  })

  it('卡片里的撤销与替换冒泡成各自的刷新事件', async () => {
    mocks.revokeScene.mockResolvedValue({ ok: true })
    mocks.replaceScene.mockResolvedValue({ ok: true })
    const wrapper = mountPanel(MAP, {
      isGm: true,
      scene: {
        occurrence_id: 'random:0:0:wolf_carcass', source: 'random:wolf_carcass', id: 'wolf_carcass',
        premise: 'A carcass has dragged them out of the treeline.', status: 'open',
        present: [{ creature_id: 'wolf', count: 2, name: 'Wolf' }],
        at_ref: 'beacon', at: 150, remaining_minutes: 150, destination: 'mill',
      },
    })
    await flushPromises()

    await wrapper.get('[data-testid="scene-card-revoke"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('scene-revoked')).toBeTruthy()

    await wrapper.get('[data-testid="scene-card-replace"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('scene-replaced')).toBeTruthy()
    expect(mocks.replaceScene).toHaveBeenCalledWith('g1', {
      occurrence_id: 'random:0:0:wolf_carcass',
    })
  })
})

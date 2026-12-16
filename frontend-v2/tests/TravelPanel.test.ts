import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'

/**
 * 旅程面板只做三件事：显示服务端算好的数字、把玩家想去的地方报上去、
 * 让 GM 批准或拒绝。它自己不做任何判断——所以这里的断言也只落在
 * "数字原样显示"和"点了按钮调了哪个接口"上。
 */
const mocks = vi.hoisted(() => ({
  travelOptions: vi.fn(),
  requestTravel: vi.fn(),
  decideTravel: vi.fn(),
}))

vi.mock('../src/api/travel', () => mocks)
vi.mock('../src/api/client', () => ({
  errorMessage: (cause: unknown) => String(cause),
}))

import TravelPanel from '../src/components/play/TravelPanel.vue'

const locations = [
  { id: 'pier', name: '码头' },
  { id: 'beacon', name: '灯塔' },
  { id: 'mill', name: '磨坊' },
]

function options(overrides: Record<string, unknown> = {}) {
  return {
    ok: true,
    origin: 'pier',
    transports: ['foot', 'horse'],
    paces: ['slow', 'normal', 'fast'],
    destinations: [
      {
        ref: 'beacon', miles: 3, minutes: 60, segments: 1,
        surfaces: ['road'], route: ['pier', 'beacon'], marker: 'story',
      },
      {
        ref: 'mill', miles: 15, minutes: 300, segments: 2,
        surfaces: ['road'], route: ['pier', 'beacon', 'mill'], marker: '',
      },
    ],
    unreachable: ['skerry'],
    request: null,
    ...overrides,
  }
}

function mountPanel(props: Record<string, unknown> = {}) {
  return mount(TravelPanel, {
    global: { plugins: [i18n] },
    props: { gameKey: 'g1', locations, ...props },
  })
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  mocks.travelOptions.mockReset()
  mocks.requestTravel.mockReset()
  mocks.decideTravel.mockReset()
  mocks.travelOptions.mockResolvedValue(options())
})

describe('TravelPanel', () => {
  it('把服务端算好的时长与段数原样显示', async () => {
    const wrapper = mountPanel()
    await flushPromises()

    expect(wrapper.text()).toContain('从 码头 出发')
    expect(wrapper.text()).toContain('60 分钟')
    expect(wrapper.text()).toContain('300 分钟')
    expect(wrapper.text()).toContain('2 个旅行日')
    // 剧情地点标出来：它是"到了不会挨一仗"的那一类。
    expect(wrapper.text()).toContain('剧情地点')
    // 有坐标但没有路，是事实不是缺数据。
    expect(wrapper.text()).toContain('无路可达：skerry')
  })

  it('地图不参与旅程时说明白，而不是显示一个空列表', async () => {
    mocks.travelOptions.mockResolvedValue({ ok: false, code: 'travel_unavailable', destinations: [], unreachable: [] })

    const wrapper = mountPanel()
    await flushPromises()

    expect(wrapper.text()).toContain('这张地图暂不参与旅程。')
    expect(wrapper.find('.travel-go').exists()).toBe(false)
  })

  it('挂在不属于它的位置上时，不参与旅程的地图什么都不显示', async () => {
    // 场景面板里旅程只是其中一块：一句"这张地图暂不参与旅程"在那儿是杂物，
    // 玩家也没有任何可做的动作。地图面板保留这句话，那里它就是整个区域。
    mocks.travelOptions.mockResolvedValue({ ok: false, code: 'travel_unavailable', destinations: [], unreachable: [] })

    const wrapper = mountPanel({ hideWhenUnavailable: true })
    await flushPromises()

    expect(wrapper.find('.travel-panel').exists()).toBe(false)
    expect(wrapper.text()).toBe('')
  })

  it('停点存在（journey_halted）时整块隐藏，不再提供注定被拒的普通旅行', async () => {
    mocks.travelOptions.mockResolvedValue({
      ok: false, code: 'journey_halted', error_code: 'journey_halted',
      destinations: [], unreachable: [], request: null,
    })

    const wrapper = mountPanel()
    await flushPromises()

    expect(wrapper.find('.travel-panel').exists()).toBe(false)
    expect(mocks.requestTravel).not.toHaveBeenCalled()
  })

  it('支持旅程的地图照常显示，不会因为可选隐藏而整块消失', async () => {
    const wrapper = mountPanel({ hideWhenUnavailable: true })
    await flushPromises()

    expect(wrapper.find('.travel-panel').exists()).toBe(true)
    expect(wrapper.text()).toContain('60 分钟')
  })

  it('玩家按「申请前往」只提交申请，不期待立刻位移', async () => {
    mocks.requestTravel.mockResolvedValue({ ok: true, pending: true })
    const wrapper = mountPanel()
    await flushPromises()

    await wrapper.get('.travel-go').trigger('click')
    await flushPromises()

    expect(mocks.requestTravel).toHaveBeenCalledTimes(1)
    expect(mocks.requestTravel.mock.calls[0][1]).toMatchObject({
      destination: 'beacon', transport: 'foot', pace: 'normal',
    })
  })

  it('GM 看到的是「直接前往」', async () => {
    const wrapper = mountPanel({ isGm: true })
    await flushPromises()

    expect(wrapper.get('.travel-go').text()).toContain('直接前往')
  })

  it('待批时玩家只看到一行说明，没有裁决按钮', async () => {
    mocks.travelOptions.mockResolvedValue(options({
      request: {
        request_id: 'r1', requested_by: 'u1', actor_id: 'player:u1',
        destination: 'beacon', transport: 'foot', pace: 'normal',
        status: 'pending', reason: '', requested_at: 0,
      },
    }))
    const wrapper = mountPanel()
    await flushPromises()

    expect(wrapper.text()).toContain('等待主持人裁决')
    expect(wrapper.find('.travel-approve').exists()).toBe(false)
    // 一次只有一个待批：申请按钮这时候不该还能按。
    expect(wrapper.find('.travel-go').exists()).toBe(false)
  })

  it('GM 批准待批的那一程', async () => {
    mocks.travelOptions.mockResolvedValue(options({
      request: {
        request_id: 'r1', requested_by: 'u1', actor_id: 'player:u1',
        destination: 'beacon', transport: 'foot', pace: 'normal',
        status: 'pending', reason: '', requested_at: 0,
      },
    }))
    mocks.decideTravel.mockResolvedValue({ ok: true, approved: true })
    const wrapper = mountPanel({ isGm: true })
    await flushPromises()

    await wrapper.get('.travel-approve').trigger('click')
    await flushPromises()

    expect(mocks.decideTravel).toHaveBeenCalledWith('g1', {
      request_id: 'r1', approve: true, reason: '',
    })
  })

  it('被拒时显示原因', async () => {
    mocks.travelOptions.mockResolvedValue(options({
      request: {
        request_id: 'r1', requested_by: 'u1', actor_id: 'player:u1',
        destination: 'beacon', transport: 'foot', pace: 'normal',
        status: 'rejected', reason: '路上有人盯着', requested_at: 0,
      },
    }))
    const wrapper = mountPanel()
    await flushPromises()

    expect(wrapper.text()).toContain('路上有人盯着')
  })
})

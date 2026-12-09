import { flushPromises, mount } from '@vue/test-utils'
import type { VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import type { Player, TravelRequestRow } from '../src/api/types'

/**
 * 待批的旅程在 GM 侧栏里，不在只有打开地图才看得见的地方。
 *
 * 断言只落在这三件事上：有人等的时候说出来，批准/拒绝调的是同一个接口，
 * 批准之后整局要重读（队伍真的走了）。
 */
const mocks = vi.hoisted(() => ({
  travelOptions: vi.fn(),
  requestTravel: vi.fn(),
  decideTravel: vi.fn(),
  loadMapProjection: vi.fn(),
}))

vi.mock('../src/api/travel', () => mocks)
vi.mock('../src/api/client', () => ({
  errorMessage: (cause: unknown) => String(cause),
}))
vi.mock('../src/features/maps/mapLoader', () => ({
  loadMapProjection: mocks.loadMapProjection,
}))

import TravelApprovalCard from '../src/features/play/travel/TravelApprovalCard.vue'

const PLAYERS = [{ user_id: 'u1', character_name: '布林' }] as unknown as Player[]

function request(overrides: Partial<TravelRequestRow> = {}): TravelRequestRow {
  return {
    request_id: 'r1',
    requested_by: 'u1',
    actor_id: 'player:u1',
    destination: 'beacon',
    transport: 'foot',
    pace: 'normal',
    status: 'pending',
    reason: '',
    requested_at: 0,
    preview: {
      ref: 'beacon', miles: 3, minutes: 600, estimate: null, segments: 1,
      surfaces: ['road'], route: ['pier', 'beacon'], marker: '',
    },
    ...overrides,
  }
}

function options(withRequest: TravelRequestRow | null) {
  return {
    ok: true,
    origin: 'pier',
    transports: ['foot'],
    paces: ['normal'],
    destinations: [],
    unreachable: [],
    request: withRequest,
  }
}

// 轮询用的调度器是共享的：不卸载上一个用例的卡片，它的任务会跟着真定时器
// 活到下一个用例，假定时器就再也不发火。
let mounted: VueWrapper | null = null

function mountCard() {
  mounted = mount(TravelApprovalCard, {
    global: { plugins: [i18n] },
    props: { gameKey: 'g1', players: PLAYERS },
  })
  return mounted
}

afterEach(() => {
  mounted?.unmount()
  mounted = null
})

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  mocks.travelOptions.mockReset()
  mocks.decideTravel.mockReset()
  mocks.loadMapProjection.mockReset()
  mocks.loadMapProjection.mockResolvedValue({
    locations: [{ id: 'pier', name: '码头' }, { id: 'beacon', name: '灯塔' }],
  })
})

describe('TravelApprovalCard', () => {
  it('没人等的时候什么都不显示', async () => {
    mocks.travelOptions.mockResolvedValue(options(null))

    const wrapper = mountCard()
    await flushPromises()

    expect(wrapper.find('[data-testid="gm-travel-pending"]').exists()).toBe(false)
    expect(wrapper.text()).toBe('')
  })

  it('有人等的时候说出谁要去哪、大概多久', async () => {
    mocks.travelOptions.mockResolvedValue(options(request()))

    const wrapper = mountCard()
    await flushPromises()

    // 地点 id 变成玩家看得懂的名字，申请人用角色名而不是 uid。
    expect(wrapper.text()).toContain('布林 申请前往 灯塔')
    expect(wrapper.text()).toContain('600 分钟')
    expect(wrapper.text()).toContain('1 个旅行日')
  })

  it('批准走的是那张待批单，并让整局重读', async () => {
    mocks.travelOptions.mockResolvedValue(options(request()))
    mocks.decideTravel.mockResolvedValue({ ok: true, approved: true })

    const wrapper = mountCard()
    await flushPromises()
    await wrapper.findAll('button').find(item => item.text() === '批准')!.trigger('click')
    await flushPromises()

    expect(mocks.decideTravel).toHaveBeenCalledWith('g1', {
      request_id: 'r1', approve: true, reason: '',
    })
    expect(wrapper.emitted('changed')).toHaveLength(1)
  })

  it('拒绝会写明理由，理由就是玩家之后看到的那句话', async () => {
    mocks.travelOptions.mockResolvedValue(options(request()))
    mocks.decideTravel.mockResolvedValue({ ok: true, approved: false })

    const wrapper = mountCard()
    await flushPromises()
    await wrapper.findAll('button').find(item => item.text() === '拒绝')!.trigger('click')
    await flushPromises()

    expect(mocks.decideTravel).toHaveBeenCalledWith('g1', {
      request_id: 'r1', approve: false, reason: '拒绝',
    })
  })

  it('地点名字取不到时退回地点 id，申请仍然看得懂', async () => {
    mocks.travelOptions.mockResolvedValue(options(request()))
    mocks.loadMapProjection.mockRejectedValue(new Error('map unavailable'))

    const wrapper = mountCard()
    await flushPromises()

    expect(wrapper.text()).toContain('布林 申请前往 beacon')
  })

  it('同一局只取一次地点名字，但会继续问「有人申请吗」', async () => {
    vi.useFakeTimers()
    try {
      mocks.travelOptions.mockResolvedValue(options(request()))

      const wrapper = mountCard()
      await flushPromises()
      await vi.advanceTimersByTimeAsync(16_000)
      await flushPromises()

      expect(mocks.travelOptions.mock.calls.length).toBeGreaterThan(1)
      expect(mocks.loadMapProjection).toHaveBeenCalledTimes(1)
      expect(wrapper.find('[data-testid="gm-travel-pending"]').exists()).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })
})

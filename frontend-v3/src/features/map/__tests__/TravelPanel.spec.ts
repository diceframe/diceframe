import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  travelOptions: vi.fn(),
  requestTravel: vi.fn(),
  decideTravel: vi.fn(),
}))

vi.mock('@/api/modules/map', () => ({
  mapApi: {
    travelOptions: mocks.travelOptions,
    requestTravel: mocks.requestTravel,
    decideTravel: mocks.decideTravel,
  },
}))

import TravelPanel from '../TravelPanel.vue'
import { ApiError } from '@/api/client'
import { i18n, useAppLocale } from '@/lib/i18n'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function options(destinationRefs: string[], extra: Record<string, unknown> = {}) {
  return {
    ok: true,
    origin: 'here',
    transports: ['foot'],
    paces: ['normal'],
    destinations: destinationRefs.map(ref => ({
      ref, miles: 1, minutes: 10, estimate: null, segments: 1,
      surfaces: [], route: [ref], marker: '',
    })),
    unreachable: [],
    ...extra,
  }
}

const baseProps = {
  gameKey: 'g1',
  isGm: true,
  locations: [
    { id: 'here', name: 'Here' },
    { id: 'a', name: 'Alpha' },
    { id: 'b', name: 'Beta' },
  ],
  currentLocationId: 'here',
  selectedRef: 'a',
  hideWhenUnavailable: true,
}

describe('TravelPanel', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    mocks.travelOptions.mockReset()
    mocks.requestTravel.mockReset()
    mocks.decideTravel.mockReset()
    useAppLocale().locale.value = 'en'
  })

  it('shows an in-place retry when the first compact request fails', async () => {
    mocks.travelOptions.mockRejectedValueOnce(new Error('network down')).mockResolvedValueOnce(options(['a']))
    const wrapper = mount(TravelPanel, {
      props: { ...baseProps, hideWhenUnavailable: true },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    const error = wrapper.find('[data-testid="travel-error"]')
    expect(error.exists()).toBe(true)
    expect(error.text()).toContain('network down')

    const retry = error.findAll('button')[0]!
    await retry.trigger('click')
    await flushPromises()
    expect(mocks.travelOptions).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[data-testid="travel-error"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Alpha')
  })

  it('clears the previous game and ignores its late options response', async () => {
    const firstGame = deferred<ReturnType<typeof options>>()
    const secondGame = deferred<ReturnType<typeof options>>()
    mocks.travelOptions.mockImplementation((gameKey: string) => (
      gameKey === 'g1' ? firstGame.promise : secondGame.promise
    ))
    const wrapper = mount(TravelPanel, {
      props: { ...baseProps },
      global: { plugins: [i18n] },
    })
    firstGame.resolve(options(['a'], { request: { request_id: 'r1', status: 'pending', requested_by: 'gm', actor_id: 'gm', destination: 'a', transport: 'foot', pace: 'normal', reason: '', requested_at: 1 } }))
    await flushPromises()
    expect(wrapper.text()).toContain('asks to go to')

    await wrapper.setProps({ gameKey: 'g2' })
    await flushPromises()
    // The previous game's pending approval banner is gone immediately.
    expect(wrapper.text()).not.toContain('asks to go to')
    expect(wrapper.text()).not.toContain('Alpha')

    secondGame.resolve(options(['b']))
    await flushPromises()
    expect(wrapper.text()).toContain('Beta')

    // Late response for the old game must not overwrite game 2.
    firstGame.resolve(options(['a']))
    await flushPromises()
    expect(wrapper.text()).toContain('Beta')
    expect(wrapper.text()).not.toContain('Alpha')
  })

  it('refetches authoritative options after a pending-travel conflict', async () => {
    mocks.travelOptions
      .mockResolvedValueOnce(options(['a']))
      .mockResolvedValueOnce(options(['a'], {
        request: {
          request_id: 'r1', status: 'pending', requested_by: 'gm', actor_id: 'gm',
          destination: 'a', transport: 'foot', pace: 'normal', reason: '', requested_at: 1,
        },
      }))
    mocks.requestTravel.mockRejectedValueOnce(new ApiError('travel request already pending', 409, 'TRAVEL_REQUEST_PENDING'))
    const wrapper = mount(TravelPanel, {
      props: { ...baseProps },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    const { t } = useAppLocale()
    const submit = wrapper.findAll('button').find(b => b.text().includes(t('travelAsk')) || b.text().includes(t('travelGo')))
    expect(submit).toBeTruthy()
    await submit!.trigger('click')
    await flushPromises()

    expect(mocks.travelOptions).toHaveBeenCalledTimes(2)
    const error = wrapper.find('[data-testid="travel-error"]')
    expect(error.exists()).toBe(true)
    expect(error.text()).toContain('travel request already pending')
    expect(wrapper.text()).toContain('asks to go to')
  })

  it('shows pending approval banner for unseated GM when options.ok is false and maps requested_by to player name', async () => {
    mocks.travelOptions.mockResolvedValueOnce({
      ok: false,
      code: 'no_known_location',
      destinations: [],
      unreachable: [],
      request: {
        request_id: 'req-9',
        status: 'pending',
        requested_by: 'u1',
        actor_id: 'player:u1',
        destination: 'a',
        transport: 'foot',
        pace: 'normal',
        reason: '',
        requested_at: 10,
      },
    })
    mocks.decideTravel.mockResolvedValueOnce({ ok: true, approved: true })
    mocks.travelOptions.mockResolvedValueOnce({
      ok: false,
      code: 'no_known_location',
      destinations: [],
      unreachable: [],
      request: null,
    })

    const wrapper = mount(TravelPanel, {
      props: {
        ...baseProps,
        hideWhenUnavailable: true,
        players: [{ user_id: 'u1', character_name: 'Aria' }],
      },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    const banner = wrapper.find('[data-testid="travel-pending-banner"]')
    expect(banner.exists()).toBe(true)
    expect(banner.text()).toContain('Aria')
    expect(banner.text()).toContain('Alpha')

    await wrapper.find('[data-testid="travel-approve-btn"]').trigger('click')
    await flushPromises()
    expect(mocks.decideTravel).toHaveBeenCalledWith('g1', {
      request_id: 'req-9',
      approve: true,
      reason: '',
    })
  })

  it('sends actor_id when GM starts travel and disables submit in readonly preview mode', async () => {
    mocks.travelOptions.mockResolvedValue(options(['a']))
    mocks.requestTravel.mockResolvedValue({ ok: true })

    const gmWrapper = mount(TravelPanel, {
      props: {
        ...baseProps,
        players: [
          { user_id: 'u1', character_name: 'Aria' },
          { user_id: 'u2', character_name: 'Borin' },
        ],
        activeUserId: 'u2',
      },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    await gmWrapper.find('[data-testid="travel-submit-btn"]').trigger('click')
    await flushPromises()
    expect(mocks.requestTravel).toHaveBeenCalledWith('g1', expect.objectContaining({
      destination: 'a',
      actor_id: 'player:u2',
    }))
    gmWrapper.unmount()

    const readonlyWrapper = mount(TravelPanel, {
      props: {
        ...baseProps,
        isGm: false,
        readonly: true,
        players: [{ user_id: 'u1', character_name: 'Aria' }],
      },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    expect(readonlyWrapper.find('[data-testid="travel-submit-btn"]').attributes('disabled')).toBeDefined()
    readonlyWrapper.unmount()
  })
})

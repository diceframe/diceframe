import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import MarketInstallProgress from '@/components/MarketInstallProgress.vue'
import { beforeEach, expect, it, vi } from 'vitest'
import { api, buildApiUrl } from '@/api/client'
import { marketPost, transfers } from './marketTransfer'

vi.mock('@/api/client', () => ({ api: vi.fn(), buildApiUrl: vi.fn() }))

beforeEach(() => {
  vi.mocked(buildApiUrl).mockReset().mockImplementation(path => '/api' + path)
  vi.mocked(api).mockReset()
})

it('keeps parallel transfers independent and stops polling after success or failure', async () => {
  vi.useFakeTimers()
  try {
    let finish!: () => void
    let fail!: () => void
    vi.mocked(api).mockImplementation(async (_, init) => {
      if (init?.method === 'POST') {
        return new Promise<void>((resolve, reject) => {
          if (!finish) finish = resolve
          else fail = () => reject(new Error('failed'))
        })
      }
      const first = new Headers(init?.headers).get('X-DiceFrame-Transfer') === new Headers(vi.mocked(api).mock.calls[0]![1]?.headers).get('X-DiceFrame-Transfer')
      return { stage: 'downloading', done: first ? 5 : 7, total: first ? 10 : 0 }
    })
    const a = marketPost('a', '/one', '{}')
    const b = marketPost('b', '/two', '{}')
    await vi.advanceTimersByTimeAsync(600)
    expect(transfers.get('a')?.done).toBe(5)
    expect(transfers.get('b')?.total).toBe(0)
    fail()
    await expect(b).rejects.toThrow('failed')
    expect(transfers.has('a')).toBe(true)
    finish()
    await a
    expect(transfers.size).toBe(0)
    expect(vi.getTimerCount()).toBe(0)
  } finally {
    vi.useRealTimers()
  }
})

it('shows a percentage only while downloading a known size', async () => {
  const wrapper = mount(MarketInstallProgress, { props: { transferKey: 'test', label: 'Installing' } })
  try {
    transfers.set('test', { stage: 'downloading', done: 1000, total: 2000 })
    await nextTick()
    expect(wrapper.text()).toContain('50%')
    expect(wrapper.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('50')
    transfers.set('test', { stage: 'downloading', done: 1000, total: 0 })
    await nextTick()
    expect(wrapper.text()).not.toContain('%')
    expect(wrapper.get('[role="progressbar"]').attributes('aria-valuenow')).toBeUndefined()
    transfers.set('test', { stage: 'installing', done: 2000, total: 2000 })
    await nextTick()
    expect(wrapper.text()).toBe('Installing')
  } finally {
    wrapper.unmount()
    transfers.delete('test')
  }
})

it('keeps the install alive when the optional progress endpoint fails', async () => {
  vi.useFakeTimers()
  try {
    let finish!: () => void
    vi.mocked(api).mockImplementationOnce(() => new Promise<void>(resolve => { finish = resolve }))
      .mockRejectedValueOnce(new Error('unavailable'))
    const install = marketPost('old', '/install', '{}')
    await vi.advanceTimersByTimeAsync(600)
    expect(transfers.get('old')?.stage).toBe('unavailable')
    expect(vi.getTimerCount()).toBe(0)
    finish()
    await install
    expect(transfers.has('old')).toBe(false)
  } finally {
    vi.useRealTimers()
  }
})

it('submits once without the optional header when a legacy cross-origin server denies preflight', async () => {
  vi.mocked(buildApiUrl).mockReturnValue('https://legacy.example/api/install')
  vi.mocked(api).mockImplementation(async (_, init) => {
    if (new Headers(init?.headers).has('X-DiceFrame-Transfer')) throw new TypeError('Failed to fetch')
    return { ok: true }
  })
  await expect(marketPost('legacy', '/install', '{}')).resolves.toEqual({ ok: true })
  const posts = vi.mocked(api).mock.calls.filter(([, init]) => init?.method === 'POST')
  expect(posts).toEqual([['/install', { method: 'POST', body: '{}' }]])
  expect(transfers.has('legacy')).toBe(false)
})

it('checks remote progress support before posting and never retries a failed mutation', async () => {
  vi.mocked(buildApiUrl).mockReturnValue('https://new.example/api/install')
  vi.mocked(api).mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('lost response'))
  await expect(marketPost('new', '/install', '{}')).rejects.toThrow('lost response')
  const calls = vi.mocked(api).mock.calls
  expect(calls).toHaveLength(2)
  expect(calls[0]?.[0]).toBe('/plugins/marketplace/progress')
  expect(calls[1]?.[1]?.method).toBe('POST')
  const token = new Headers(calls[0]?.[1]?.headers).get('X-DiceFrame-Transfer')
  expect(token).toMatch(/^[a-f0-9]{32}$/)
  expect(new Headers(calls[1]?.[1]?.headers).get('X-DiceFrame-Transfer')).toBe(token)
})

it('does not send the install to another backend after a server switch during the probe', async () => {
  vi.mocked(buildApiUrl).mockReturnValueOnce('https://first.example/api/install')
    .mockReturnValue('https://second.example/api/install')
  vi.mocked(api).mockResolvedValueOnce({})
  await expect(marketPost('switch', '/install', '{}')).rejects.toMatchObject({ name: 'AbortError' })
  expect(api).toHaveBeenCalledTimes(1)
  expect(vi.mocked(api).mock.calls[0]?.[0]).toBe('/plugins/marketplace/progress')
})

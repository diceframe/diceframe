import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import MarketInstallProgress from '@/components/MarketInstallProgress.vue'
import { expect, it, vi } from 'vitest'
import { api } from '@/api/client'
import { marketPost, transfers } from './marketTransfer'

vi.mock('@/api/client', () => ({ api: vi.fn() }))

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

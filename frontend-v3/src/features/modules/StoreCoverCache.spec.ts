import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { expect, it, vi } from 'vitest'
import { api } from '@/api/client'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import StoreCoverCache from '@/pages/settings/StoreCoverCache.vue'

vi.mock('@/api/client', () => ({ api: vi.fn(), errorMessage: String }))
it('only clears thumbnails after confirmation and reports the remaining cache', async () => {
  const pinia = createPinia()
  const toast = useToastStore(pinia)
  const mock = vi.mocked(api)
  mock.mockResolvedValueOnce({ files: 2, bytes: 3072, limit_bytes: 1048576 })
  const wrapper = mount(StoreCoverCache, { global: { plugins: [i18n, pinia] } })
  await flushPromises()
  expect(wrapper.text()).toContain('3.0 KB')
  const clear = wrapper.get('[data-testid="clear-store-covers"]')
  await clear.trigger('click')
  toast.settleConfirm(false)
  await flushPromises()
  expect(mock).toHaveBeenCalledTimes(1)
  await clear.trigger('click')
  mock.mockResolvedValueOnce({ files: 1, bytes: 1024, limit_bytes: 1048576, removed_files: 1, removed_bytes: 2048, failed_files: 1 })
  toast.settleConfirm(true)
  await flushPromises()
  expect(wrapper.text()).toContain('1.0 KB')
  expect(toast.items.at(-1)?.kind).toBe('warning')
  await clear.trigger('click')
  mock.mockResolvedValueOnce({ files: 0, bytes: 0, limit_bytes: 1048576, removed_files: 1, removed_bytes: 1024, failed_files: 0 })
  toast.settleConfirm(true)
  await flushPromises()
  expect(clear.attributes('disabled')).toBeDefined()
  expect(mock.mock.calls.map(c => c[0])).toEqual([
    '/modules/stores/cover-cache-info', '/modules/stores/cover-cache-clear', '/modules/stores/cover-cache-clear',
  ])
  expect(JSON.parse(String(mock.mock.lastCall?.[1]?.body))).toEqual({ confirmed: true })
  wrapper.unmount()
})

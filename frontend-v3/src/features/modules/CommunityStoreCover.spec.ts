import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import { api } from '@/api/client'
import { mutationInvalidationScope } from '@/api/requestCache'
import { clearStoreCoverCache } from '@/composables/useStoreCover'
import StoreCover from './StoreCover.vue'
import CommunityStoreItem from './CommunityStoreItem.vue'

vi.mock('@/api/client', () => ({ api: vi.fn() }))
const digest = 'a'.repeat(64)
const data = 'data:image/jpeg;base64,/9j/2Q=='
const row = {
  id: 'pack', name: 'Harbor', description: 'Night', version: '1.0.0', stats: {},
  state: 'install' as const, artifact: { path: 'a.dfplugin', sha256: digest },
}
let enter: () => void
let leave: () => void
const disconnect = vi.fn()
beforeEach(() => {
  vi.mocked(api).mockReset()
  clearStoreCoverCache()
  vi.stubGlobal('IntersectionObserver', class {
    constructor(callback: (entries: { isIntersecting: boolean }[]) => void) {
      enter = () => callback([{ isIntersecting: true }])
      leave = () => callback([{ isIntersecting: false }])
    }
    observe() {}
    disconnect = disconnect
  })
})
afterEach(() => vi.unstubAllGlobals())

function card(cover_sha256?: string) {
  return mount(CommunityStoreItem, {
    props: { storeId: 'shop', row: { ...row, cover_sha256 }, stats: {}, saved: false, busy: false },
    global: { plugins: [i18n] },
  })
}

it('loads an in-view cover through the selected store without any third-party URL', async () => {
  vi.mocked(api).mockResolvedValueOnce({ cover_data_url: data })
  const wrapper = card(digest)
  await flushPromises()
  expect(api).not.toHaveBeenCalled()
  enter()
  await flushPromises()
  const [path, init] = vi.mocked(api).mock.calls[0]
  expect(path).toBe('/modules/stores/cover')
  expect(mutationInvalidationScope(path)).toBeNull()
  expect(JSON.parse(String(init?.body))).toEqual({ store_id: 'shop', id: 'pack', cover_sha256: digest })
  expect(wrapper.get('img').attributes('src')).toBe(data)
  await wrapper.get('img').trigger('error')
  expect(wrapper.find('img').exists()).toBe(false)
  expect(wrapper.text()).toContain('Harbor')
  wrapper.unmount()
  expect(disconnect).toHaveBeenCalled()
})

it('ignores late data after a store change and never embeds an external response', async () => {
  let finish!: (response: object) => void
  vi.mocked(api).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  const wrapper = card(digest)
  await flushPromises()
  enter()
  await wrapper.setProps({ storeId: 'other' })
  finish({ cover_data_url: data })
  vi.mocked(api).mockResolvedValueOnce({ cover_data_url: 'https://example.org/private.png' })
  enter()
  await flushPromises()
  expect(wrapper.find('img').exists()).toBe(false)
  wrapper.unmount()
})

it('keeps unillustrated cards fully functional without network requests', async () => {
  const wrapper = card()
  await flushPromises()
  expect(api).not.toHaveBeenCalled()
  expect(wrapper.find('img').exists()).toBe(false)
  await wrapper.get('[data-testid="bookmark"]').trigger('click')
  expect(wrapper.emitted('bookmark')).toHaveLength(1)
  wrapper.unmount()
})

it('resolves official art through the owner API and never requests an arbitrary image URL', async () => {
  const remote = { ...row, cover_sha256: digest, cover_url: 'https://bad.example/b.png' }
  const wrapper = mount(StoreCover, {
    props: { row: remote },
    global: { plugins: [i18n] },
  })
  vi.mocked(api).mockResolvedValueOnce({ cover_data_url: data })
  await flushPromises()
  enter()
  await flushPromises()
  expect(vi.mocked(api).mock.calls[0][0]).toBe('/modules/stores/official-cover')
  expect(wrapper.get('img').attributes('src')).toBe(data)
  await wrapper.get('img').trigger('error')
  expect(wrapper.find('[data-testid="default-art"]').exists()).toBe(true)
  wrapper.unmount()
})

it('shows installed art first unless the package belongs to a different source', async () => {
  const wrapper = mount(StoreCover, {
    props: { row: { ...row, cover_sha256: digest }, installedUrl: 'blob:local' },
    global: { plugins: [i18n] },
  })
  expect(wrapper.get('img').attributes('src')).toBe('blob:local')
  expect(api).not.toHaveBeenCalled()
  await wrapper.setProps({ row: { ...row, source_conflict: true } })
  expect(wrapper.find('img').exists()).toBe(false)
  wrapper.unmount()
})

it('retains loaded cover across leave/re-enter and retries transient failures on next view', async () => {
  vi.mocked(api).mockRejectedValueOnce(new Error('temporary')).mockResolvedValueOnce({ cover_data_url: data })
  const wrapper = card(digest)
  await flushPromises()
  enter()
  await flushPromises()
  expect(wrapper.find('img').exists()).toBe(false)
  leave()
  enter()
  await flushPromises()
  expect(wrapper.get('img').attributes('src')).toBe(data)
  expect(api).toHaveBeenCalledTimes(2)
  // Leaving and re-entering keeps the loaded cover without flashing or refetching.
  leave()
  expect(wrapper.get('img').attributes('src')).toBe(data)
  enter()
  await flushPromises()
  expect(api).toHaveBeenCalledTimes(2)
  wrapper.unmount()
})

it('only invalidates /modules cache for community store install, not other store actions', () => {
  expect(mutationInvalidationScope('/modules/stores/install')).toEqual({ prefixes: ['/modules'] })
  for (const action of ['add', 'remove', 'cover-cache-clear', 'interaction-like', 'interaction-connect']) {
    expect(mutationInvalidationScope('/modules/stores/' + action)).toBeNull()
  }
})

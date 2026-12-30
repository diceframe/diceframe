import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { beforeEach, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import { copyToClipboard } from '@/lib/browser'
import { api } from '@/api/client'
import { useToastStore } from '@/stores/useToastStore'
import CommunityStores from './CommunityStores.vue'

vi.mock('@/lib/browser', () => ({ copyToClipboard: vi.fn() }))
vi.mock('@/api/client', () => ({ api: vi.fn(), errorMessage: String }))
const mock = vi.mocked(api)
const store = { id: 'store-a', name: 'Community', url: 'https://example.org/store.json' }
const features = ['likes', 'ratings', 'favorites']
const catalog = {
  entries: [{ id: 'pack', name: 'Pine Harbor', stats: { likes: 3 }, state: 'install' }],
  interactions: { protocol: 1, features, privacy_url: 'https://example.org/privacy' },
}
const status = (connected: boolean) => ({
  connected, features, favorites_enabled: false, favorites: null, personal: {},
  stats: { pack: { likes: 12, rating_count: 0, rating_average: null } },
})
const action = () => mock.mock.lastCall?.[0].split('/').pop()
const body = () => JSON.parse(String(mock.mock.lastCall?.[1]?.body))
beforeEach(() => {
  mock.mockReset()
  localStorage.clear()
})
async function open(initial: object | Error, connected = false) {
  const pinia = createPinia()
  mock.mockResolvedValueOnce({ stores: [store] }).mockResolvedValueOnce({ ...catalog, interaction_connected: connected, interaction_sync_enabled: connected })
  if (initial instanceof Error) mock.mockRejectedValueOnce(initial)
  else mock.mockResolvedValueOnce(initial)
  const wrapper = mount(CommunityStores, {
    global: { plugins: [pinia, i18n], stubs: { DfModal: { template: '<div><slot /></div>' } } },
  })
  expect(wrapper.find('[data-testid="community-market"]').exists()).toBe(true)
  await flushPromises()
  await wrapper.get('select').setValue(store.id)
  await flushPromises()
  const click = async (id: string) => {
    await wrapper.get('[data-testid="' + id + '"]').trigger('click')
    await flushPromises()
  }
  return { wrapper, click, toast: useToastStore(pinia) }
}

it('requires consent, keeps the grant store-specific, replaces ratings and clears the active score', async () => {
  const { wrapper, click, toast } = await open(status(false))
  expect(action()).toBe('interaction-status')
  expect(wrapper.get('article').text()).toContain('12')
  expect(wrapper.find('[data-testid="like"]').exists()).toBe(false)
  await click('online-settings')
  await wrapper.get('section form').trigger('submit')
  await flushPromises()
  expect(action()).toBe('interaction-status')
  expect(toast.confirmReq?.content).toContain('example.org')
  mock.mockResolvedValueOnce(status(true))
  toast.settleConfirm(true)
  await flushPromises()
  expect(body()).toEqual({ store_id: store.id, accepted: true })
  mock.mockResolvedValueOnce({ id: 'pack', personal: { liked: true, rating: null }, stats: { likes: 13 } })
  await click('like')
  expect(body()).toEqual({ store_id: store.id, id: 'pack', liked: true })
  for (const stars of [3, 5, null]) {
    mock.mockResolvedValueOnce({ id: 'pack', personal: { liked: true, rating: stars }, stats: { likes: 13 } })
    await click('stars-' + (stars ?? 5))
    expect(body()).toEqual({ store_id: store.id, id: 'pack', stars })
  }
  await wrapper.get('select').setValue('')
  expect(wrapper.find('article').exists()).toBe(false)
  expect(wrapper.find('[data-testid="online-settings"]').exists()).toBe(false)
  wrapper.unmount()
})

it('separates local and online bookmarks and reloads a conflict without overwriting', async () => {
  localStorage.setItem('df.store.favorites.store-a', '["pack"]')
  const { wrapper, click, toast } = await open(status(true))
  await click('online-settings')
  await click('sync')
  mock.mockResolvedValueOnce({ favorites_enabled: true, favorites: { ids: [], revision: 4 } })
  toast.settleConfirm(true)
  await flushPromises()
  expect(body()).toEqual({ store_id: store.id, enabled: true })
  expect(wrapper.get('[data-testid="bookmark"]').attributes('aria-pressed')).toBe('false')
  mock.mockRejectedValueOnce({ code: 'store_sync_conflict' }).mockResolvedValueOnce({
    ...status(true), favorites_enabled: true, favorites: { ids: ['pack'], revision: 5 },
  })
  await click('bookmark')
  expect(action()).toBe('interaction-status')
  expect(mock.mock.calls.filter(([path]) => path.endsWith('interaction-favorite'))).toHaveLength(1)
  expect(wrapper.get('[data-testid="bookmark"]').attributes('aria-pressed')).toBe('true')
  expect(localStorage.getItem('df.store.favorites.store-a')).toBe('["pack"]')
  wrapper.unmount()
})

it('still offers local bookmarks and installation when only the interaction service is down', async () => {
  const { wrapper, click } = await open(new Error('offline'))
  expect(wrapper.get('article').text()).toContain('Pine Harbor')
  await click('bookmark')
  expect(localStorage.getItem('df.store.favorites.store-a')).toBe('["pack"]')
  expect(action()).toBe('interaction-status')
  wrapper.unmount()
})

it('lets a connected owner disable sync even when the store is offline', async () => {
  const { wrapper, click } = await open(new Error('offline'), true)
  await click('online-settings')
  mock.mockResolvedValueOnce({ favorites_enabled: false, favorites: null })
  await click('sync')
  expect(body()).toEqual({ store_id: store.id, enabled: false })
  expect(wrapper.find('[data-testid="sync"]').exists()).toBe(false)
  expect(wrapper.find('[data-testid="like"]').exists()).toBe(false)
  wrapper.unmount()
})

it('copies only the complete pairing code and clears it on store switch', async () => {
  const { wrapper, click } = await open(status(true))
  await click('online-settings')
  const pair_code = 'store-prefix.one-use-code'
  mock.mockResolvedValueOnce({ pair_code, expires_in: 600 })
  await click('pair')
  vi.mocked(copyToClipboard).mockResolvedValueOnce(true)
  await click('copy-code')
  expect(copyToClipboard).toHaveBeenCalledWith(pair_code)
  await wrapper.get('select').setValue('')
  expect(wrapper.text()).not.toContain(pair_code)
  wrapper.unmount()
})

it('keeps the new link but hides voting until personal state can be read', async () => {
  const { wrapper, click, toast } = await open(status(false))
  await click('online-settings')
  await wrapper.get('section form').trigger('submit')
  mock.mockResolvedValueOnce({ ...status(true), personal_unavailable: true })
  toast.settleConfirm(true)
  await flushPromises()
  expect(wrapper.find('[data-testid="like"]').exists()).toBe(false)
  expect(wrapper.find('[data-testid="stars-1"]').exists()).toBe(false)
  expect(wrapper.find('[data-testid="retry-status"]').exists()).toBe(true)
  mock.mockResolvedValueOnce(status(true))
  await click('retry-status')
  expect(wrapper.find('[data-testid="like"]').exists()).toBe(true)
  wrapper.unmount()
})

it('can forget an unreachable identity without losing the subscription', async () => {
  const { wrapper, click, toast } = await open(new Error('offline'), true)
  await click('online-settings')
  await click('forget-device')
  expect(action()).toBe('interaction-status')
  mock.mockResolvedValueOnce({ connected: false }).mockRejectedValueOnce(new Error('offline'))
  toast.settleConfirm(true)
  await flushPromises()
  const call = mock.mock.calls.find(([path]) => path.endsWith('interaction-disconnect'))
  expect(JSON.parse(String(call?.[1]?.body))).toEqual({ store_id: store.id, forget: true })
  expect(mock.mock.calls.some(([path]) => path.endsWith('/remove'))).toBe(false)
  expect(wrapper.get('article').text()).toContain('Pine Harbor')
  wrapper.unmount()
})

import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import { api } from '@/api/client'
import CommunityStores from './CommunityStores.vue'

vi.mock('@/api/client', () => ({ api: vi.fn(), errorMessage: String }))
it('only fetches a selected store, keeps favorites local and never contacts Hub', async () => {
  const store = { id: 'store-a', name: 'Community', url: 'https://example.org/store.json' }
  const entries = [{ id: 'pack', version: '1.0.0', name: 'Pine Harbor', stats: { likes: 43 }, state: 'install' }]
  vi.mocked(api).mockResolvedValueOnce({ stores: [store] }).mockResolvedValueOnce({ entries })
  const wrapper = mount(CommunityStores, {
    global: { plugins: [createPinia(), i18n], stubs: { DfModal: { template: '<div><slot /></div>' } } },
  })
  expect(wrapper.find('[data-testid="community-market"]').exists()).toBe(true)
  await flushPromises()
  expect(api).toHaveBeenCalledTimes(1)
  const original = i18n.global.locale.value
  for (const [lang, prefix] of [['zh-CN', ''], ['en', '/en'], ['ja', '/en']] as const) {
    i18n.global.locale.value = lang
    await flushPromises()
    const guide = wrapper.get('a')
    expect(guide.attributes('href')).toBe('https://diceframe.com' + prefix + '/docs/community-store')
    expect(guide.attributes('rel')).toContain('noreferrer')
    expect(guide.text()).not.toContain('storeGuide')
  }
  i18n.global.locale.value = original
  await wrapper.get('select').setValue(store.id)
  await flushPromises()
  expect(wrapper.text()).toContain('Pine Harbor')
  expect(wrapper.text()).toContain('43')
  await wrapper.get('article button[aria-pressed]').trigger('click')
  expect(wrapper.get('article button[aria-pressed]').attributes('aria-pressed')).toBe('true')
  expect(vi.mocked(api).mock.calls.map(([url]) => url)).toEqual(['/modules/stores/list', '/modules/stores/browse'])
  wrapper.unmount()
})

import { flushPromises, shallowMount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { describe, expect, it, vi } from 'vitest'
import PluginsPage from '../PluginsPage.vue'
import PluginInstalledRow from '../PluginInstalledRow.vue'
import PluginMarketCard from '../PluginMarketCard.vue'
import DfInput from '@/components/ui/DfInput.vue'

const api = vi.hoisted(() => ({ list: vi.fn(), marketplace: vi.fn() }))
vi.mock('@/api/endpoints', () => ({
  pluginsApi: { ...api, content: () => ({ items: [{ id: 'lore' }] }), themes: () => ({}), tools: () => ({}), uiExtensions: () => ({}) },
  systemApi: { tunnelStatus: () => ({}) },
  lorebookApi: { books: () => ({}) },
  configApi: { get: () => ({}) },
}))
vi.mock('@/api/client', () => ({ peekApiCache: () => undefined }))
vi.mock('@/lib/i18n', () => ({ useAppLocale: () => ({ t: (key: string) => key }) }))
vi.mock('@/composables', () => ({ usePageRefresh: vi.fn() }))
vi.mock('vue-router', () => ({ useRouter: () => ({}) }))

const packs = [{ id: 'story', plugin_type: 'content-pack' }, { id: 'assets', plugin_type: 'content-pack' }]
const bridge = { id: 'qq-napcat', name: 'OneBot', plugin_type: 'channel-adapter' }

describe('plugin tab totals', () => {
  it.each([true, false])('matches visible rows with a bridge present: %s', async hasBridge => {
    const plugins = hasBridge ? [bridge] : []
    api.list.mockResolvedValue({ plugins: [...plugins, ...packs] })
    api.marketplace.mockResolvedValue({ items: [...plugins, { id: 'story', category: 'content-pack' }] })
    const page = shallowMount(PluginsPage, {
      global: { plugins: [createPinia()], renderStubDefaultSlot: true },
    })
    await flushPromises()
    const tab = (key: string) => page.findAll('button').find(button => button.text().startsWith(key))!
    expect(tab('pluginsInstalledTab').text()).toBe(`pluginsInstalledTab (${plugins.length})`)
    expect(page.findAllComponents(PluginInstalledRow)).toHaveLength(plugins.length)
    expect(tab('pluginContentTab').text()).toBe('pluginContentTab (1)')
    expect(tab('pluginCatAll')).toBeDefined()
    expect(page.text()).not.toContain('pluginCatContent')
    await tab('pluginCatTheme').trigger('click')
    expect(page.findAllComponents(PluginInstalledRow)).toHaveLength(0)
    expect(tab('pluginsInstalledTab').text()).toBe(`pluginsInstalledTab (${plugins.length})`)
    await tab('pluginCatAll').trigger('click')
    await tab('pluginMarketplaceTab').trigger('click')
    expect(tab('pluginMarketplaceTab').text()).toBe(`pluginMarketplaceTab (${plugins.length})`)
    expect(page.findAllComponents(PluginMarketCard)).toHaveLength(plugins.length)
    page.getComponent(DfInput).vm.$emit('update:modelValue', 'missing')
    await flushPromises()
    expect(page.findAllComponents(PluginMarketCard)).toHaveLength(0)
    expect(tab('pluginMarketplaceTab').text()).toBe(`pluginMarketplaceTab (${plugins.length})`)
    page.unmount()
  })
})

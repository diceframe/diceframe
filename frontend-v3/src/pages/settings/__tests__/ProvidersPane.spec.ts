import { reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  fetchProviderModels: vi.fn(),
  push: vi.fn(),
}))

vi.mock('vue-router', () => ({ useRouter: () => ({ push: mocks.push }) }))

vi.mock('@/api/endpoints', () => ({
  configApi: { fetchProviderModels: mocks.fetchProviderModels },
}))

const storeMock = {
  config: reactive({ ai_providers: [] as unknown[], llm_provider_ref: '' }),
  savedConfig: reactive({ ai_providers: [] as unknown[] }),
  loaded: true,
  hasConfiguredProvider: false,
  savePatch: vi.fn(),
  testProvider: vi.fn(),
}

vi.mock('@/stores/useSettingsStore', () => ({
  useSettingsStore: () => storeMock,
}))
vi.mock('@/stores/useGamesStore', () => ({
  useGamesStore: () => ({ games: [] }),
}))
vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn(), confirm: vi.fn() }),
}))

import ProvidersPane from '../ProvidersPane.vue'
import { i18n } from '@/lib/i18n'

describe('ProvidersPane quick add and catalog', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    document.body.innerHTML = ''
    storeMock.config.ai_providers = []
    storeMock.config.llm_provider_ref = ''
    mocks.fetchProviderModels.mockReset()
    mocks.fetchProviderModels.mockResolvedValue({ models: ['model-alpha', 'model-beta'] })
  })

  it('adds a preset without prefilling stale models and opens the catalog after refresh', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(ProvidersPane, {
      global: { plugins: [i18n, pinia] },
      attachTo: document.body,
    })

    const quick = wrapper.findAll('button').find(btn => btn.text().includes('DeepSeek'))
    expect(quick).toBeTruthy()
    await quick!.trigger('click')
    expect(wrapper.html()).not.toContain('deepseek-chat')

    const refresh = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('providerRefreshCatalog')))
    expect(refresh).toBeTruthy()
    await refresh!.trigger('click')
    await flushPromises()

    expect(mocks.fetchProviderModels).toHaveBeenCalledTimes(1)
    const dialog = document.body.textContent || ''
    expect(dialog).toContain('model-alpha')
    expect(dialog).toContain('model-beta')
    wrapper.unmount()
  })
})

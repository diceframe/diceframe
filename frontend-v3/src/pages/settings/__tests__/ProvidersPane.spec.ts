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
    storeMock.testProvider.mockReset()
    storeMock.testProvider.mockResolvedValue({ ok: true, message: 'ok' })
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

  it('does not send image-only models to the chat connection test', async () => {
    storeMock.config.ai_providers = [{
      id: 'ark-images',
      name: 'Ark Seedream',
      base_url: 'https://ark.cn-beijing.volces.com/api/v3',
      api_format: 'openai',
      models: ['doubao-seedream-5-5-261028'],
      model_capabilities: { 'doubao-seedream-5-5-261028': 'image' },
    }]
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(ProvidersPane, {
      global: { plugins: [i18n, pinia] },
      attachTo: document.body,
    })
    await flushPromises()

    const test = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('testConnection')))
    expect(test).toBeTruthy()
    await test!.trigger('click')
    await flushPromises()

    expect(storeMock.testProvider).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain(i18n.global.t('testConnectionImageOnly'))
    wrapper.unmount()
  })

  it('tests mixed providers with their chat model, never the image model', async () => {
    storeMock.config.ai_providers = [{
      id: 'mixed',
      name: 'Mixed Provider',
      base_url: 'https://ark.cn-beijing.volces.com/api/v3',
      api_format: 'openai',
      models: ['doubao-seedream-5-5-261028', 'doubao-seed-chat'],
      model_capabilities: {
        'doubao-seedream-5-5-261028': 'image',
        'doubao-seed-chat': 'chat',
      },
    }]
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(ProvidersPane, {
      global: { plugins: [i18n, pinia] },
      attachTo: document.body,
    })
    await flushPromises()

    const test = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('testConnection')))
    expect(test).toBeTruthy()
    await test!.trigger('click')
    await flushPromises()

    expect(storeMock.testProvider).toHaveBeenCalledWith(expect.objectContaining({
      provider_id: 'mixed',
      model: 'doubao-seed-chat',
    }))
    wrapper.unmount()
  })
})

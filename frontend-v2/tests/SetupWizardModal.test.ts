import { describe, expect, it, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { i18n } from '../src/i18n'
import SetupWizardModal from '../src/features/onboarding/SetupWizardModal.vue'
import { useSettingsStore } from '../src/stores/useSettingsStore'

describe('SetupWizardModal (new ai_providers contract)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'zh-CN'
  })

  it('saves provider through ai_providers + ai_provider_key_<id> and binds llm_provider_ref', async () => {
    const store = useSettingsStore()
    store.config = { ai_providers: [] }
    const saveProvidersSpy = vi.spyOn(store, 'saveProviders').mockResolvedValue([])
    const saveSectionSpy = vi.spyOn(store, 'saveSection').mockResolvedValue([])
    const testSpy = vi.spyOn(store, 'testProvider').mockResolvedValue({ ok: true, response: 'pong' })

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'overview', component: { template: '<div />' } },
        { path: '/create', name: 'create', component: { template: '<div />' } },
      ],
    })
    const wrapper = mount(SetupWizardModal, {
      global: { plugins: [i18n, router], stubs: { Teleport: true } },
    })

    await wrapper.get('[data-testid="wizard-preset-openai"]').trigger('click')
    await wrapper.get('[data-testid="wizard-provider-key"]').setValue('sk-test-key')
    await wrapper.get('[data-testid="wizard-next-step"]').trigger('click')

    await wrapper.get('[data-testid="wizard-model-input"]').setValue('gpt-4.1-mini')
    await wrapper.get('[data-testid="wizard-test-btn"]').trigger('click')
    await flushPromises()
    expect(testSpy).toHaveBeenCalledWith(expect.objectContaining({
      baseUrl: 'https://api.openai.com/v1',
      apiFormat: 'openai',
      model: 'gpt-4.1-mini',
    }))

    await wrapper.get('[data-testid="wizard-save-btn"]').trigger('click')
    await flushPromises()

    expect(saveProvidersSpy).toHaveBeenCalledTimes(1)
    const savedProviders = saveProvidersSpy.mock.calls[0][0]
    expect(savedProviders[0]).toMatchObject({
      id: 'openai',
      name: 'OpenAI',
      base_url: 'https://api.openai.com/v1',
      api_format: 'openai',
    })
    expect(store.secrets['ai_provider_key_openai']).toBe('sk-test-key')
    expect(store.config.llm_provider_ref).toBe('openai')
    expect(store.config.model).toBe('gpt-4.1-mini')
    expect(saveSectionSpy).toHaveBeenCalledWith(['llm_provider_ref', 'model'])
    expect(wrapper.emitted('completed')).toHaveLength(1)
  })
})

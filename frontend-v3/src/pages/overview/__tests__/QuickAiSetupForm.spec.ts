import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import QuickAiSetupForm from '../QuickAiSetupForm.vue'

vi.mock('@/api/endpoints', () => ({
  configApi: {
    fetchProviderModels: vi.fn().mockResolvedValue({ models: ['deepseek-chat', 'deepseek-reasoner'] }),
  },
}))

vi.mock('@/stores/useSettingsStore', () => ({
  isValidProviderBaseUrl: (url: string) => /^https?:\/\//i.test(url),
  useSettingsStore: () => ({
    config: { ai_providers: [] },
    hasConfiguredProvider: false,
    testProvider: vi.fn().mockResolvedValue({ ok: true }),
    savePatch: vi.fn().mockResolvedValue({}),
  }),
}))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}))

describe('QuickAiSetupForm', () => {
  it('does not pre-fill a stale model for provider presets and renders API Key help drawer', () => {
    setActivePinia(createPinia())
    const wrapper = mount(QuickAiSetupForm, { props: { showActions: true } })
    const vm = wrapper.vm as unknown as { canSave: boolean }
    expect(vm.canSave).toBe(false)
    expect(wrapper.html()).not.toContain('deepseek-chat')
    expect(wrapper.html()).toContain('https://platform.deepseek.com/api_keys')
  })
})

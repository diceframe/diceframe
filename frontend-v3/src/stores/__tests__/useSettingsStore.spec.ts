import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { isValidProviderBaseUrl, useSettingsStore } from '../useSettingsStore'
import { configApi } from '@/api/endpoints'

vi.mock('@/api/endpoints', () => ({
  configApi: {
    get: vi.fn(),
    save: vi.fn(),
    testProvider: vi.fn(),
  },
}))

describe('useSettingsStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('validates provider base_url format', () => {
    expect(isValidProviderBaseUrl('https://api.openai.com/v1')).toBe(true)
    expect(isValidProviderBaseUrl('http://127.0.0.1:11434/v1')).toBe(true)
    expect(isValidProviderBaseUrl('http://localhost:8000/v1')).toBe(true)
    expect(isValidProviderBaseUrl('')).toBe(false)
    expect(isValidProviderBaseUrl('   ')).toBe(false)
    expect(isValidProviderBaseUrl('api.openai.com/v1')).toBe(false)
    expect(isValidProviderBaseUrl('ftp://example.com')).toBe(false)
    expect(isValidProviderBaseUrl('http://')).toBe(false)
  })

  it('requires valid base_url and non-empty model in hasConfiguredProvider', () => {
    const store = useSettingsStore()

    store.config = {
      llm_provider_ref: 'p1',
      model: 'gpt-4o',
      ai_providers: [{ id: 'p1', name: 'P1', base_url: '', api_format: 'openai', models: ['gpt-4o'] }],
    }
    expect(store.hasConfiguredProvider).toBe(false)

    store.config = {
      llm_provider_ref: 'p1',
      model: '   ',
      ai_providers: [{ id: 'p1', name: 'P1', base_url: 'https://api.openai.com/v1', api_format: 'openai', models: ['gpt-4o'] }],
    }
    expect(store.hasConfiguredProvider).toBe(false)

    store.config = {
      llm_provider_ref: 'p1',
      model: 'gpt-4o',
      ai_providers: [{ id: 'p1', name: 'P1', base_url: 'https://api.openai.com/v1', api_format: 'openai', models: ['gpt-4o'] }],
    }
    expect(store.hasConfiguredProvider).toBe(true)
  })

  it('rejects invalid base_url before calling save or testProvider', async () => {
    const store = useSettingsStore()

    await expect(store.savePatch({
      ai_providers: [{ id: 'bad', name: 'Bad', base_url: 'not-a-url', api_format: 'openai', models: ['m1'] }],
    })).rejects.toThrow()
    expect(configApi.save).not.toHaveBeenCalled()

    await expect(store.testProvider({
      base_url: 'ftp://invalid.local',
      model: 'm1',
    })).rejects.toThrow()
    expect(configApi.testProvider).not.toHaveBeenCalled()

    vi.mocked(configApi.testProvider).mockResolvedValue({ ok: true, message: 'ok' })
    const res = await store.testProvider({
      base_url: 'https://api.deepseek.com/v1',
      model: 'deepseek-chat',
    })
    expect(res.ok).toBe(true)
    expect(configApi.testProvider).toHaveBeenCalledWith({
      base_url: 'https://api.deepseek.com/v1',
      model: 'deepseek-chat',
    })
  })
})

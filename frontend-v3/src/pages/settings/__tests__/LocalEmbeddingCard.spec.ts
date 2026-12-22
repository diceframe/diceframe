import { reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  embeddingModels: vi.fn(),
  installEmbedding: vi.fn(),
  activateEmbedding: vi.fn(),
  refreshEmbeddingCatalog: vi.fn(),
  uninstallEmbedding: vi.fn(),
}))

vi.mock('@/api/endpoints', () => ({
  configApi: {
    embeddingModels: mocks.embeddingModels,
    installEmbedding: mocks.installEmbedding,
    activateEmbedding: mocks.activateEmbedding,
    refreshEmbeddingCatalog: mocks.refreshEmbeddingCatalog,
    uninstallEmbedding: mocks.uninstallEmbedding,
  },
}))

const settings = reactive({
  config: {
    embedding_enabled: true,
    embedding_source: 'local',
    embedding_local_model_id: '',
    embedding_config_revision: 'rev-1',
    embedding_custom_mirror_url: '',
    ai_providers: [],
  },
  load: vi.fn(async () => {}),
})

vi.mock('@/stores/useSettingsStore', () => ({
  useSettingsStore: () => settings,
}))
vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}))

import LocalEmbeddingCard from '../LocalEmbeddingCard.vue'
import { i18n } from '@/lib/i18n'

describe('LocalEmbeddingCard', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'zh-CN'
    settings.config.embedding_local_model_id = ''
    settings.config.embedding_config_revision = 'rev-1'
    settings.load.mockClear()
    for (const fn of Object.values(mocks)) fn.mockReset()
  })

  it('renders backend status as installed and activates with the config revision', async () => {
    mocks.embeddingModels.mockResolvedValue({
      models: [{ id: 'bge-small-zh-v1.5', display_name: 'BGE Small', status: 'installed' }],
    })
    mocks.activateEmbedding.mockResolvedValue({ ok: true })
    const wrapper = mount(LocalEmbeddingCard, {
      global: { plugins: [i18n] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('BGE Small')
    expect(wrapper.text()).toContain(i18n.global.t('embeddingModelStatusInstalled'))
    const enable = wrapper.findAll('button').find(btn => btn.text().trim() === i18n.global.t('embeddingModelEnable'))
    expect(enable).toBeTruthy()
    await enable!.trigger('click')
    await flushPromises()

    expect(mocks.activateEmbedding).toHaveBeenCalledWith('bge-small-zh-v1.5', 'rev-1')
    expect(settings.load).toHaveBeenCalled()
    wrapper.unmount()
  })

  it('refreshes the default remote catalog url', async () => {
    mocks.embeddingModels.mockResolvedValue({ models: [] })
    mocks.refreshEmbeddingCatalog.mockResolvedValue({ ok: true })
    const wrapper = mount(LocalEmbeddingCard, {
      global: { plugins: [i18n] },
    })
    await flushPromises()

    const refresh = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('settingsEmbedRefresh')))
    expect(refresh).toBeTruthy()
    await refresh!.trigger('click')
    await flushPromises()

    expect(mocks.refreshEmbeddingCatalog).toHaveBeenCalledWith(
      'https://raw.githubusercontent.com/diceframe/diceframe-models/main/catalog/index.json',
    )
    wrapper.unmount()
  })
})

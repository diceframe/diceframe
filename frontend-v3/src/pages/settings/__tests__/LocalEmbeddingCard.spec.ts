import { reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  test: vi.fn(),
  error: vi.fn(),
  embeddingModels: vi.fn(),
  installEmbedding: vi.fn(),
  activateEmbedding: vi.fn(),
  refreshEmbeddingCatalog: vi.fn(),
  uninstallEmbedding: vi.fn(),
}))

vi.mock('@/api/endpoints', () => ({
  configApi: {
    test: mocks.test,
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
    embedding_provider_ref: 'vec',
    embedding_model: 'embed-v5',
    ai_providers: [{ id: 'vec', models: ['embed-v5'] }],
  },
  load: vi.fn(async () => {}),
})

vi.mock('@/stores/useSettingsStore', () => ({
  useSettingsStore: () => settings,
}))
vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ success: vi.fn(), error: mocks.error, info: vi.fn(), warning: vi.fn() }),
}))

import LocalEmbeddingCard from '../LocalEmbeddingCard.vue'
import { i18n } from '@/lib/i18n'

describe('LocalEmbeddingCard', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'zh-CN'
    settings.config.embedding_source = 'local'
    settings.config.embedding_provider_ref = 'vec'
    settings.config.embedding_model = 'embed-v5'
    settings.config.embedding_local_model_id = ''
    settings.config.embedding_config_revision = 'rev-1'
    settings.load.mockClear()
    for (const fn of Object.values(mocks)) fn.mockReset()
  })

  async function clickTest() {
    mocks.embeddingModels.mockResolvedValue({ models: [] })
    mocks.test.mockResolvedValue({ ok: true })
    const wrapper = mount(LocalEmbeddingCard, { global: { plugins: [i18n] } })
    await flushPromises()
    const button = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('testConnection')))
    await button!.trigger('click')
    await flushPromises()
    wrapper.unmount()
  }

  it('tests the selected external provider and model without sending credentials', async () => {
    settings.config.embedding_source = 'external'
    await clickTest()
    expect(mocks.test).toHaveBeenCalledWith('embedding', {
      embedding_source: 'external', provider_id: 'vec', model: 'embed-v5',
    })
  })

  it('tests the local draft without sending the previous provider', async () => {
    settings.config.embedding_local_model_id = 'local-a'
    await clickTest()
    expect(mocks.test).toHaveBeenCalledWith('embedding', {
      embedding_source: 'local', embedding_local_model_id: 'local-a',
    })
  })

  it.each([
    ['', 'embed-v5', 'modelRoutingChooseProvider'],
    ['deleted', 'embed-v5', 'modelRoutingChooseProvider'],
    ['vec', '', 'modelRoutingChooseModel'],
  ])('blocks an incomplete external selection (%s, %s)', async (provider, model, key) => {
    settings.config.embedding_source = 'external'
    settings.config.embedding_provider_ref = provider
    settings.config.embedding_model = model
    await clickTest()
    expect(mocks.test).not.toHaveBeenCalled()
    expect(mocks.error).toHaveBeenCalledWith(i18n.global.t(key))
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

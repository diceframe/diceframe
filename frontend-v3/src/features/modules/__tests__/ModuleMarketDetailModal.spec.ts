import { defineComponent } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ModuleMarketDetailModal from '../ModuleMarketDetailModal.vue'
import type { ModuleMarketItem } from '../api'

const hubDetailMock = vi.fn()
const hubReadmeMock = vi.fn()
const hubRatingsMock = vi.fn()

vi.mock('@/api/endpoints', () => ({
  pluginsApi: {
    hubDetail: (...args: unknown[]) => hubDetailMock(...args),
    hubReadme: (...args: unknown[]) => hubReadmeMock(...args),
    hubRatings: (...args: unknown[]) => hubRatingsMock(...args),
    likePlugin: vi.fn(),
    ratePlugin: vi.fn(),
    deletePluginRating: vi.fn(),
  },
}))

vi.mock('@/lib/i18n', () => ({
  normalizeLocale: (v: string) => v || 'zh-CN',
  useAppLocale: () => ({
    locale: { value: 'zh-CN' },
    t: (key: string) => key,
  }),
}))

const DfModalStub = defineComponent({
  name: 'DfModal',
  props: { open: Boolean, title: String },
  template: '<div v-if="open" data-testid="modal-stub"><slot /><div data-testid="modal-footer"><slot name="footer" /></div></div>',
})

function makeItem(overrides: Partial<ModuleMarketItem> = {}): ModuleMarketItem {
  return {
    id: 'demo-pack',
    name: 'Demo Pack',
    version: '1.0.0',
    description: 'Demo description',
    languages: ['zh-CN'],
    ...overrides,
  }
}

describe('ModuleMarketDetailModal', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    hubDetailMock.mockReset()
    hubReadmeMock.mockReset()
    hubRatingsMock.mockReset()
    hubReadmeMock.mockResolvedValue({ markdown: '# Demo' })
    hubRatingsMock.mockResolvedValue({})
  })

  it('renders open-repository button from marketplace item even when hub detail fails', async () => {
    hubDetailMock.mockRejectedValue(new Error('hub unavailable'))

    const wrapper = mount(ModuleMarketDetailModal, {
      props: { item: makeItem({ repository_url: 'https://github.com/diceframe/demo-pack' }) },
      global: {
        stubs: {
          DfModal: DfModalStub,
          RouterLink: { template: '<a><slot /></a>' },
          ModuleMarketLanguagePreview: true,
        },
      },
    })
    await flushPromises()

    const link = wrapper.get('[data-testid="module-market-open-repo"]')
    expect(link.attributes('href')).toBe('https://github.com/diceframe/demo-pack')
    expect(link.attributes('target')).toBe('_blank')
    expect(link.attributes('rel')).toBe('noopener noreferrer')
    expect(link.text()).toContain('openRepository')
  })

  it('prefers repository_url from hub detail and ignores unsafe URL schemes', async () => {
    hubDetailMock.mockResolvedValue({
      repository_url: 'https://github.com/diceframe/hub-canonical-repo',
    })

    const wrapper = mount(ModuleMarketDetailModal, {
      props: { item: makeItem({ repository_url: 'javascript:alert(1)' }) },
      global: {
        stubs: {
          DfModal: DfModalStub,
          RouterLink: { template: '<a><slot /></a>' },
          ModuleMarketLanguagePreview: true,
        },
      },
    })
    await flushPromises()

    const link = wrapper.get('[data-testid="module-market-open-repo"]')
    expect(link.attributes('href')).toBe('https://github.com/diceframe/hub-canonical-repo')
  })

  it('omits repository button when neither item nor hub detail provides an http(s) URL', async () => {
    hubDetailMock.mockResolvedValue({ repository_url: 'javascript:void(0)' })

    const wrapper = mount(ModuleMarketDetailModal, {
      props: { item: makeItem({ repository_url: '' }) },
      global: {
        stubs: {
          DfModal: DfModalStub,
          RouterLink: { template: '<a><slot /></a>' },
          ModuleMarketLanguagePreview: true,
        },
      },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="module-market-open-repo"]').exists()).toBe(false)
  })

  it('shows version upgrade badge and single-pack update button when an update is available', async () => {
    hubDetailMock.mockResolvedValue({})

    const wrapper = mount(ModuleMarketDetailModal, {
      props: {
        item: makeItem({
          installed: true,
          installed_version: '1.0.0',
          latest_version: '1.3.0',
          update_available: true,
        }),
      },
      global: {
        stubs: {
          DfModal: DfModalStub,
          RouterLink: { template: '<a><slot /></a>' },
          ModuleMarketLanguagePreview: true,
        },
      },
    })
    await flushPromises()

    expect(wrapper.get('[data-testid="module-detail-update-badge"]').text()).toContain('v1.0.0 → v1.3.0')
    expect(wrapper.get('[data-testid="modal-footer"]').text()).toContain('update')
  })
})

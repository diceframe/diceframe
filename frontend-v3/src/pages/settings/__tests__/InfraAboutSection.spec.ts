import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const apiMocks = vi.hoisted(() => ({
  runtimeLogs: vi.fn(),
  clearRuntimeLogs: vi.fn(),
  exportRuntimeLogs: vi.fn(),
}))

vi.mock('@/api/endpoints', () => ({
  systemApi: {
    runtimeLogs: apiMocks.runtimeLogs,
    clearRuntimeLogs: apiMocks.clearRuntimeLogs,
    exportRuntimeLogs: apiMocks.exportRuntimeLogs,
  },
}))

vi.mock('@/stores/useSettingsStore', () => ({
  useSettingsStore: () => ({
    config: { update_channel: 'stable', test_timeout_seconds: 15 },
    savePatch: vi.fn(),
  }),
}))

import { i18n } from '@/lib/i18n'
import InfraAboutSection from '../InfraAboutSection.vue'

describe('InfraAboutSection official downloads link', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'zh-CN'
    apiMocks.runtimeLogs.mockReset()
    apiMocks.runtimeLogs.mockResolvedValue({ retention_days: 7, file_count: 0, total_bytes: 0 })
  })

  afterEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('points to /#download for zh locales and /en#download for non-zh locales', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(InfraAboutSection, {
      global: {
        plugins: [pinia, i18n],
        stubs: {
          AppUpdateCard: true,
          UiBundleCard: true,
        },
      },
    })
    await flushPromises()

    const link = wrapper.get('[data-testid="about-official-downloads"]')
    const websiteLink = wrapper.get('[data-testid="about-official-website"]')
    const docsLink = wrapper.get('[data-testid="about-official-docs"]')
    expect(link.attributes('href')).toBe('https://diceframe.com/#download')
    expect(link.text()).toContain('diceframe.com/#download')
    expect(websiteLink.attributes('href')).toBe('https://diceframe.com')
    expect(docsLink.attributes('href')).toBe('https://diceframe.com/docs/guide')

    i18n.global.locale.value = 'en'
    await nextTick()
    expect(link.attributes('href')).toBe('https://diceframe.com/en#download')
    expect(link.text()).toContain('diceframe.com/en#download')
    expect(websiteLink.attributes('href')).toBe('https://diceframe.com/en')
    expect(docsLink.attributes('href')).toBe('https://diceframe.com/en/docs/guide')

    i18n.global.locale.value = 'ja'
    await nextTick()
    expect(link.attributes('href')).toBe('https://diceframe.com/en#download')
    expect(link.text()).toContain('diceframe.com/en#download')
    expect(websiteLink.attributes('href')).toBe('https://diceframe.com/en')
    expect(docsLink.attributes('href')).toBe('https://diceframe.com/en/docs/guide')

    wrapper.unmount()
  })
})

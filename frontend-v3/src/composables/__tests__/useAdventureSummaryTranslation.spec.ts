import { defineComponent, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n, useAppLocale } from '@/lib/i18n'

const mockGenerateText = vi.hoisted(() => vi.fn())

vi.mock('@/api/modules/generation', () => ({
  generationApi: {
    generateText: mockGenerateText,
  },
}))

import {
  clearAdventureSummaryTranslationCache,
  useAdventureSummaryTranslation,
} from '../useAdventureSummaryTranslation'

function mountTranslationHost(initialSummary: string) {
  const summary = ref(initialSummary)
  let api!: ReturnType<typeof useAdventureSummaryTranslation>
  const Host = defineComponent({
    setup() {
      api = useAdventureSummaryTranslation(() => ({
        identity: 'pack@1.0.0',
        summary: summary.value,
        language: 'zh-CN',
      }))
      return () => null
    },
  })
  const wrapper = mount(Host, { global: { plugins: [i18n] } })
  return { wrapper, summary, api }
}

describe('useAdventureSummaryTranslation', () => {
  beforeEach(() => {
    clearAdventureSummaryTranslationCache()
    mockGenerateText.mockReset()
    useAppLocale().locale.value = 'zh-CN'
  })

  it('translates, toggles back to original, and reuses cached result without re-requesting', async () => {
    mockGenerateText.mockResolvedValue({ ok: true, text: '一座被迷雾笼罩的港口小镇。' })
    const { wrapper, api } = mountTranslationHost('A mist-shrouded harbor town.')

    await api.toggleTranslation()
    await flushPromises()
    expect(api.translation.value).toBe('一座被迷雾笼罩的港口小镇。')
    expect(mockGenerateText).toHaveBeenCalledTimes(1)

    // Toggle back to original
    await api.toggleTranslation()
    expect(api.translation.value).toBe('')

    // Toggle back to translated: should use cache without calling API again
    await api.toggleTranslation()
    expect(api.translation.value).toBe('一座被迷雾笼罩的港口小镇。')
    expect(mockGenerateText).toHaveBeenCalledTimes(1)

    wrapper.unmount()
  })

  it('sets failed state when generation returns empty or rejects', async () => {
    mockGenerateText.mockRejectedValue(new Error('network down'))
    const { wrapper, api } = mountTranslationHost('A dark dungeon.')

    await api.toggleTranslation()
    await flushPromises()
    expect(api.translation.value).toBe('')
    expect(api.failed.value).toBe(true)

    wrapper.unmount()
  })
})

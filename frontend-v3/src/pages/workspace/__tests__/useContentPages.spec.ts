import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, ref } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  rules: vi.fn(),
  worlds: vi.fn(),
  adventures: vi.fn(),
  gameplays: vi.fn(),
  modules: vi.fn(),
  books: vi.fn(),
  lorebookWorlds: vi.fn(),
  push: vi.fn(),
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: mocks.push }),
}))

vi.mock('@/api/endpoints', () => ({
  catalogApi: {
    rules: mocks.rules,
    worlds: mocks.worlds,
    adventures: mocks.adventures,
    gameplays: mocks.gameplays,
    modules: mocks.modules,
  },
  lorebookApi: {
    books: mocks.books,
    worlds: mocks.lorebookWorlds,
  },
}))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ success: vi.fn(), error: vi.fn(), confirm: vi.fn() }),
}))

import { useContentPages, type ContentPageMode } from '../useContentPages'
import { i18n, useAppLocale } from '@/lib/i18n'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

describe('useContentPages stale responses', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    useAppLocale().locale.value = 'en'
    for (const fn of Object.values(mocks)) fn.mockReset()
    mocks.gameplays.mockResolvedValue({ gameplays: [] })
  })

  it('keeps the latest locale response and ignores a late older request', async () => {
    const staleRules = deferred<{ rules: unknown[] }>()
    const freshRules = deferred<{ rules: unknown[] }>()
    mocks.rules.mockReturnValueOnce(staleRules.promise).mockReturnValueOnce(freshRules.promise)

    const mode = ref<ContentPageMode>('rules')
    let api!: ReturnType<typeof useContentPages>
    const Harness = defineComponent({
      setup() {
        api = useContentPages(() => mode.value)
        return () => h('div')
      },
    })
    const wrapper = mount(Harness, { global: { plugins: [i18n] } })
    await vi.dynamicImportSettled?.()
    // Switch language while the English request is still pending.
    useAppLocale().locale.value = 'zh-CN'
    await Promise.resolve()
    await Promise.resolve()

    freshRules.resolve({ rules: [{ rule_id: 'rule-zh', name: '中文规则' }] })
    await Promise.resolve()
    await Promise.resolve()
    await Promise.resolve()
    expect(api.rules.value.map(rule => String((rule as { rule_id: string }).rule_id))).toEqual(['rule-zh'])
    expect(api.loading.value).toBe(false)

    // The older English request arrives (and fails) after the newer one.
    staleRules.reject(new Error('late failure'))
    await Promise.resolve()
    await Promise.resolve()
    await Promise.resolve()
    expect(api.rules.value.map(rule => String((rule as { rule_id: string }).rule_id))).toEqual(['rule-zh'])
    expect(api.loadError.value).toBe('')
    expect(api.loading.value).toBe(false)
    wrapper.unmount()
  })

  it('does not let a stale mode request overwrite the new mode data', async () => {
    const staleWorlds = deferred<{ templates: unknown[] }>()
    mocks.worlds.mockReturnValueOnce(staleWorlds.promise)
    mocks.lorebookWorlds.mockResolvedValueOnce({ worlds: [] })
    mocks.adventures.mockResolvedValueOnce({ adventures: [] })
    mocks.modules.mockResolvedValueOnce({ modules: [] })
    mocks.books.mockResolvedValueOnce({ books: [] })

    const mode = ref<ContentPageMode>('library')
    let api!: ReturnType<typeof useContentPages>
    const Harness = defineComponent({
      setup() {
        api = useContentPages(() => mode.value)
        return () => h('div')
      },
    })
    const wrapper = mount(Harness, { global: { plugins: [i18n] } })
    await Promise.resolve()
    await Promise.resolve()

    mode.value = 'rules'
    mocks.rules.mockResolvedValueOnce({ rules: [{ rule_id: 'rule-new' }] })
    mocks.gameplays.mockResolvedValueOnce({ gameplays: [] })
    await Promise.resolve()
    await Promise.resolve()
    await Promise.resolve()
    expect(api.rules.value).toHaveLength(1)

    // The old library request resolves last with different content.
    staleWorlds.resolve({ templates: [{ id: 'stale-world', name: 'Stale' }] })
    await Promise.resolve()
    await Promise.resolve()
    await Promise.resolve()
    expect(api.rules.value).toHaveLength(1)
    expect(api.worlds.value).toEqual([])
    expect(api.loading.value).toBe(false)
    wrapper.unmount()
  })
})

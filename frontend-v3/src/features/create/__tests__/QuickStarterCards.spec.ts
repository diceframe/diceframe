import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  worlds: vi.fn(),
  rules: vi.fn(),
  create: vi.fn(),
  push: vi.fn(),
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: mocks.push }),
}))

vi.mock('@/api/endpoints', () => ({
  catalogApi: {
    worlds: mocks.worlds,
    rules: mocks.rules,
  },
  gamesApi: {
    create: mocks.create,
  },
}))

vi.mock('@/lib/theme', () => ({
  useThemeState: () => ({ resolveCoverUrl: () => '' }),
}))

import QuickStarterCards from '../QuickStarterCards.vue'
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

function world(worldId: string, name: string) {
  return { world_id: worldId, name }
}

function rule(ruleId: string) {
  return { rule_id: ruleId, name: ruleId }
}

const EN_CATALOG = {
  worlds: [world('default_fantasy_en', 'English World')],
  rules: [rule('freeform_fantasy')],
}

const ZH_CATALOG = {
  worlds: [world('coc_horror', '中文恐怖')],
  rules: [rule('freeform_coc')],
}

function mountCards() {
  const pinia = createPinia()
  setActivePinia(pinia)
  return mount(QuickStarterCards, {
    props: { autoLoad: true },
    global: { plugins: [i18n, pinia] },
  })
}

describe('QuickStarterCards catalog loading', () => {
  beforeEach(() => {
    localStorage.clear()
    useAppLocale().locale.value = 'zh-CN'
    mocks.worlds.mockReset()
    mocks.rules.mockReset()
    mocks.create.mockReset()
    mocks.push.mockReset()
  })

  it('keeps the latest language catalog when an older response arrives late', async () => {
    const staleWorlds = deferred<{ templates: unknown[] }>()
    const staleRules = deferred<{ rules: unknown[] }>()
    mocks.worlds
      .mockReturnValueOnce(staleWorlds.promise)
      .mockResolvedValueOnce({ templates: EN_CATALOG.worlds })
    mocks.rules
      .mockReturnValueOnce(staleRules.promise)
      .mockResolvedValueOnce({ rules: EN_CATALOG.rules })

    const wrapper = mountCards()
    const { t, locale } = useAppLocale()
    locale.value = 'en'
    await flushPromises()

    expect(wrapper.text()).toContain(String(t('starterFantasyTitle')))
    expect(wrapper.text()).not.toContain(String(t('starterMysteryTitle')))

    // The zh-CN request (issued first) resolves last with different content.
    staleWorlds.resolve({ templates: ZH_CATALOG.worlds })
    staleRules.resolve({ rules: ZH_CATALOG.rules })
    await flushPromises()

    expect(wrapper.text()).toContain(String(t('starterFantasyTitle')))
    expect(wrapper.text()).not.toContain(String(t('starterMysteryTitle')))
    wrapper.unmount()
  })

  it('keeps the latest catalog when an older request fails late', async () => {
    const staleWorlds = deferred<{ templates: unknown[] }>()
    const staleRules = deferred<{ rules: unknown[] }>()
    mocks.worlds
      .mockReturnValueOnce(staleWorlds.promise)
      .mockResolvedValueOnce({ templates: EN_CATALOG.worlds })
    mocks.rules
      .mockReturnValueOnce(staleRules.promise)
      .mockResolvedValueOnce({ rules: EN_CATALOG.rules })

    const wrapper = mountCards()
    useAppLocale().locale.value = 'en'
    await flushPromises()

    staleWorlds.reject(new Error('stale failure'))
    staleRules.reject(new Error('stale failure'))
    await flushPromises()

    expect(wrapper.text()).toContain(String(useAppLocale().t('starterFantasyTitle')))
    expect(wrapper.text()).not.toContain(String(useAppLocale().t('starterMysteryTitle')))
    wrapper.unmount()
  })

  it('keeps the previous catalog when the current request fails', async () => {
    mocks.worlds
      .mockResolvedValueOnce({ templates: EN_CATALOG.worlds })
      .mockRejectedValueOnce(new Error('network down'))
    mocks.rules
      .mockResolvedValueOnce({ rules: EN_CATALOG.rules })
      .mockRejectedValueOnce(new Error('network down'))
    useAppLocale().locale.value = 'en'

    const wrapper = mountCards()
    await flushPromises()
    expect(wrapper.text()).toContain(String(useAppLocale().t('starterFantasyTitle')))

    useAppLocale().locale.value = 'zh-CN'
    await flushPromises()
    expect(wrapper.text()).toContain(String(useAppLocale().t('starterFantasyTitle')))
    wrapper.unmount()
  })
})

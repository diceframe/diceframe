import { expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { i18n, LOCALE_OPTIONS, useAppLocale } from '@/lib/i18n'
import { buildCreatorScaffold } from '../creatorTemplates'
import Characters from '@/pages/characters/CharactersPage.vue'
import ExportDialog from '../CreatorPackageExportDialog.vue'

const { rules, generateCharacter } = vi.hoisted(() => ({
  rules: vi.fn(), generateCharacter: vi.fn(),
}))
vi.mock('vue-router', () => ({ useRoute: () => ({ query: {} }), useRouter: () => ({}), onBeforeRouteLeave: vi.fn() }))
vi.mock('@/api/client', () => ({ getCurrentGameKey: () => '', peekApiCache: () => undefined, hasAccessToken: () => false, errorMessage: () => '' }))
vi.mock('@/stores/useToastStore', () => ({ useToastStore: () => ({ error: vi.fn() }) }))
vi.mock('@/stores/useSettingsStore', () => ({ useSettingsStore: () => ({}) }))
vi.mock('@/api/endpoints', () => {
  const empty = async () => ({})
  return {
    charactersApi: { listCards: empty }, gamesApi: {}, generationApi: { generateCharacter },
    lorebookApi: { books: empty }, catalogApi: { rules, worlds: empty, adventures: empty },
  }
})

const { locale } = useAppLocale()
const languages = LOCALE_OPTIONS.map(option => option.value)
type CardState = {
  aiPrompt: string
  doAiGenerateCharacter: () => Promise<void>
  rules: { rule_name: string }[]
}

it.each(languages)('sends the current UI language for standalone characters (%s)', async lang => {
  locale.value = lang
  rules.mockResolvedValue({ rules: [{ rule_id: 'r' }] })
  generateCharacter.mockResolvedValue({ character: { name: 'Test' } })
  const wrapper = shallowMount(Characters)
  try {
    await flushPromises()
    const state = wrapper.vm as unknown as CardState
    state.aiPrompt = 'Test'
    await state.doAiGenerateCharacter()
    expect(generateCharacter).toHaveBeenCalledWith('Test', 'r', lang)
  } finally {
    wrapper.unmount()
  }
})

it('a slow initial rule list cannot overwrite the latest locale', async () => {
  locale.value = 'en'
  let finish!: (value: unknown) => void
  rules.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    .mockResolvedValue({ rules: [{ rule_id: 'r', rule_name: 'DE' }] })
  const wrapper = shallowMount(Characters)
  try {
    await flushPromises()
    locale.value = 'de'
    await flushPromises()
    const state = wrapper.vm as unknown as CardState
    expect(state.rules[0]?.rule_name).toBe('DE')
    finish({ rules: [{ rule_id: 'r', rule_name: 'EN' }] })
    await flushPromises()
    expect(state.rules[0]?.rule_name).toBe('DE')
  } finally {
    wrapper.unmount()
  }
})

it.each(languages)('keeps the author language in new packages (%s)', lang => {
  for (const kind of ['manuscript', 'adventure'] as const) {
    locale.value = lang
    const files = buildCreatorScaffold(kind, 'Test', '', lang)
    expect(buildCreatorScaffold(kind, 'Test')).toEqual(files)
    expect(JSON.parse(files['plugin.json']!).default_locale).toBe(lang)
    if (kind === 'adventure') expect(Object.keys(files)).toContain('adventures/test/locales/' + lang + '/guide.json')
  }
})

it.each(languages)('never exports an unselected default language (%s)', async lang => {
  locale.value = lang
  const wrapper = shallowMount(ExportDialog, { props: { open: false } })
  try {
    await wrapper.setProps({ open: true })
    await flushPromises()
    const state = wrapper.vm as unknown as { supportedLocales: string[]; exportLanguage: string; toggleLocale: (tag: string) => void }
    expect(state.supportedLocales).toEqual([lang])
    expect(state.exportLanguage).toBe(lang)
    const other = lang === 'ja' ? 'de' : 'ja'
    locale.value = other
    expect(state.exportLanguage).toBe(lang)
    state.toggleLocale(other)
    state.toggleLocale(lang)
    expect(state.exportLanguage).toBe(other)
  } finally {
    wrapper.unmount()
  }
})

it('falls back per missing example without changing the author or UI locale', () => {
  const original = i18n.global.getLocaleMessage('ja')
  const previous = locale.value
  try {
    locale.value = 'de'
    const partial = { ...original, creatorExampleScene: 'テストシーン' }
    Reflect.deleteProperty(partial, 'creatorExampleAct')
    i18n.global.setLocaleMessage('ja', partial)
    const files = buildCreatorScaffold('manuscript', 'Test', '', 'ja')
    expect(files['manuscript/01-opening.md']).toContain(i18n.global.getLocaleMessage('en').creatorExampleAct)
    expect(files['manuscript/01-opening.md']).toContain('テストシーン')
    expect(JSON.parse(files['plugin.json']!).default_locale).toBe('ja')
    expect(locale.value).toBe('de')
  } finally {
    i18n.global.setLocaleMessage('ja', original)
    locale.value = previous
  }
})

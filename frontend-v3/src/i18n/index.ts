import { computed } from 'vue'
import { createI18n } from 'vue-i18n'
import zhCN from './locales/zh-CN.json'
import en from './locales/en.json'
import ja from './locales/ja.json'
import de from './locales/de.json'
import ru from './locales/ru.json'

export type AppLocale = 'zh-CN' | 'en' | 'ja' | 'de' | 'ru'

export const LOCALE_OPTIONS: Array<{ value: AppLocale; label: string; short: string }> = [
  { value: 'zh-CN', label: '简体中文', short: '中' },
  { value: 'en', label: 'English', short: 'EN' },
  { value: 'ja', label: '日本語', short: '日' },
  { value: 'de', label: 'Deutsch', short: 'DE' },
  { value: 'ru', label: 'Русский', short: 'RU' },
]

export const LOCALE_STORAGE_KEY = 'diceframe_locale'
export const LOCALE_CHOSEN_KEY = 'diceframe_locale_chosen_v1'

export function normalizeLocale(raw: unknown): AppLocale | null {
  const text = String(raw || '').trim().toLowerCase()
  if (!text) return null
  if (text === 'zh' || text.startsWith('zh-') || text.startsWith('zh_')) return 'zh-CN'
  if (text === 'ja' || text.startsWith('ja-') || text.startsWith('ja_')) return 'ja'
  if (text === 'de' || text.startsWith('de-') || text.startsWith('de_')) return 'de'
  if (text === 'ru' || text.startsWith('ru-') || text.startsWith('ru_')) return 'ru'
  if (text === 'en' || text.startsWith('en-') || text.startsWith('en_')) return 'en'
  return null
}

export function hasStoredLocaleChoice(
  storage: Pick<Storage, 'getItem'> | undefined = typeof localStorage !== 'undefined' ? localStorage : undefined,
): boolean {
  if (!storage) return false
  try {
    if (storage.getItem(LOCALE_CHOSEN_KEY) === '1') return true
    return Boolean(
      normalizeLocale(storage.getItem(LOCALE_STORAGE_KEY))
      || normalizeLocale(storage.getItem('trpg_locale')),
    )
  } catch {
    return true
  }
}

export function markLocaleChosen(
  storage: Pick<Storage, 'setItem'> | undefined = typeof localStorage !== 'undefined' ? localStorage : undefined,
): void {
  if (!storage) return
  try { storage.setItem(LOCALE_CHOSEN_KEY, '1') } catch { /* ignore */ }
}

function resolveInitialLocale(): AppLocale {
  try {
    const saved = localStorage.getItem(LOCALE_STORAGE_KEY) || localStorage.getItem('trpg_locale')
    const matched = normalizeLocale(saved)
    if (matched) return matched
  } catch { /* ignore */ }
  if (typeof navigator !== 'undefined') {
    const candidates = [...(navigator.languages || []), navigator.language].filter(Boolean)
    for (const candidate of candidates) {
      const matched = normalizeLocale(candidate)
      if (matched) return matched
    }
  }
  return 'zh-CN'
}

const initialLocale = resolveInitialLocale()
if (typeof document !== 'undefined') {
  document.documentElement.lang = initialLocale
}

export const i18n = createI18n({
  legacy: false,
  locale: initialLocale,
  fallbackLocale: 'en',
  messages: {
    'zh-CN': zhCN,
    en,
    ja,
    de,
    ru,
  },
})

export function useAppLocale() {
  const locale = computed<AppLocale>({
    get: () => i18n.global.locale.value as AppLocale,
    set: (next) => {
      i18n.global.locale.value = next
      try {
        localStorage.setItem(LOCALE_STORAGE_KEY, next)
        localStorage.setItem('trpg_locale', next)
      } catch { /* ignore */ }
      if (typeof document !== 'undefined') document.documentElement.lang = next
    },
  })

  function t(key: string, params?: Record<string, unknown>): string {
    return params ? String(i18n.global.t(key, params)) : String(i18n.global.t(key))
  }

  return { locale, t, options: LOCALE_OPTIONS }
}

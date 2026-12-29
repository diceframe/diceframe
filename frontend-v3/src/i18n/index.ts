import { computed } from 'vue'
import { createI18n } from 'vue-i18n'
import zhCN from './locales/zh-CN.json'
import en from './locales/en.json'
import ptBR from './locales/pt-BR.json'
import ja from './locales/ja.json'
import de from './locales/de.json'
import ru from './locales/ru.json'
import sourceReview from './source-review.json'
import { effectiveUiLocale, reviewedCatalog } from './policy'

export type AppLocale = 'zh-CN' | 'en' | 'pt-BR' | 'ja' | 'de' | 'ru'

export interface LocaleOption {
  value: AppLocale
  label: string
  short: string
  /** First-line paragraph indent for narrative prose (CSS length, e.g. '2em', '1em', '0'). */
  narrativeIndent: string
}

/**
 * Single source of truth for registered UI locales and their typography rules.
 * When contributing a new locale, declare `narrativeIndent` here so CSS and
 * narrative renderers pick it up automatically without per-locale CSS patches.
 */
export const LOCALE_OPTIONS: LocaleOption[] = [
  { value: 'zh-CN', label: '简体中文', short: '中', narrativeIndent: '2em' },
  { value: 'en', label: 'English', short: 'EN', narrativeIndent: '0' },
  { value: 'pt-BR', label: 'Português (Brasil)', short: 'PT-BR', narrativeIndent: '0' },
  { value: 'ja', label: '日本語', short: '日', narrativeIndent: '1em' },
  { value: 'de', label: 'Deutsch', short: 'DE', narrativeIndent: '0' },
  { value: 'ru', label: 'Русский', short: 'RU', narrativeIndent: '0' },
]

const uiLocaleOptions = LOCALE_OPTIONS.filter(option => effectiveUiLocale(option.value) === option.value)

export function resolveNarrativeIndent(rawLocale: string): string {
  const normalized = normalizeLocale(rawLocale)
  const registered = normalized ? LOCALE_OPTIONS.find(opt => opt.value === normalized) : undefined
  if (registered) return registered.narrativeIndent
  const primary = String(rawLocale || '').trim().toLowerCase().split(/[-_]/)[0]
  if (primary === 'zh') return '2em'
  if (primary === 'ja') return '1em'
  return '0'
}

function applyDocumentLocale(loc: AppLocale): void {
  if (typeof document === 'undefined') return
  document.documentElement.lang = loc
  document.documentElement.style.setProperty('--df-narrative-indent', resolveNarrativeIndent(loc))
}
export const LOCALE_STORAGE_KEY = 'diceframe_locale'
export const LOCALE_CHOSEN_KEY = 'diceframe_locale_chosen_v1'

export function normalizeLocale(raw: unknown): AppLocale | null {
  const text = String(raw || '').trim().toLowerCase()
  if (!text) return null
  if (text === 'zh' || text.startsWith('zh-') || text.startsWith('zh_')) return 'zh-CN'
  if (text === 'pt' || text.startsWith('pt-') || text.startsWith('pt_')) return 'pt-BR'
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

export const DEFAULT_LOCALE: AppLocale = 'pt-BR'

function resolveInitialLocale(): AppLocale {
  try {
    const saved = localStorage.getItem(LOCALE_STORAGE_KEY) || localStorage.getItem('trpg_locale')
    const matched = normalizeLocale(saved)
    if (matched) return effectiveUiLocale(matched)
  } catch { /* ignore */ }
  if (typeof navigator !== 'undefined') {
    const candidates = [...(navigator.languages || []), navigator.language].filter(Boolean)
    for (const candidate of candidates) {
      const matched = normalizeLocale(candidate)
      if (matched) return effectiveUiLocale(matched)
    }
  }
  return DEFAULT_LOCALE
}

const initialLocale = resolveInitialLocale()
applyDocumentLocale(initialLocale)

export const i18n = createI18n({
  legacy: false,
  locale: initialLocale,
  fallbackLocale: 'en',
  messages: {
    'zh-CN': zhCN,
    en,
    'pt-BR': ptBR,
    ja: reviewedCatalog(en, ja, { ...sourceReview.baseline, ...sourceReview.reviews.ja }),
    de: reviewedCatalog(en, de, { ...sourceReview.baseline, ...sourceReview.reviews.de }),
    ru: reviewedCatalog(en, ru, { ...sourceReview.baseline, ...sourceReview.reviews.ru }),
  },
})

export function getActiveLocale(): AppLocale {
  return normalizeLocale(i18n.global.locale.value) || DEFAULT_LOCALE
}

export function useAppLocale() {
  const locale = computed<AppLocale>({
    get: () => i18n.global.locale.value as AppLocale,
    set: (next) => {
      const display = effectiveUiLocale(next)
      i18n.global.locale.value = display
      try {
        localStorage.setItem(LOCALE_STORAGE_KEY, next)
        localStorage.setItem('trpg_locale', next)
      } catch { /* ignore */ }
      applyDocumentLocale(display)
    },
  })

  function t(key: string, params?: Record<string, unknown>): string {
    return params ? String(i18n.global.t(key, params)) : String(i18n.global.t(key))
  }

  return { locale, t, options: uiLocaleOptions }
}

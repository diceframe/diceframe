import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { i18n, LOCALE_STORAGE_KEY, normalizeLocale, type Locale, type MessageKey } from '@/i18n'

import { effectiveUiLocale } from '@/i18n/policy'

export type { Locale }

export function useLocale() {
  let composer: ReturnType<typeof useI18n<{ message: Record<MessageKey, string> }, Locale>>
  try {
    composer = useI18n<{ message: Record<MessageKey, string> }, Locale>({ useScope: 'global' })
  } catch {
    composer = i18n.global as unknown as ReturnType<typeof useI18n<{ message: Record<MessageKey, string> }, Locale>>
  }

  function setLocale(next: Locale) {
    composer.locale.value = effectiveUiLocale(normalizeLocale(next))
    localStorage.setItem(LOCALE_STORAGE_KEY, next)
  }

  function t(key: MessageKey, params?: Record<string, string | number>): string {
    return composer.t(key, params || {})
  }

  const isEnglish = computed(() => composer.locale.value === 'en')

  return { locale: composer.locale, setLocale, t, isEnglish }
}

import { normalizeLocale, type AppLocale } from './index'

const speechLocales: Record<AppLocale, string> = {
  'zh-CN': 'zh-CN', en: 'en-US', ja: 'ja-JP', de: 'de-DE', ru: 'ru-RU',
}

export function speechLocale(locale: string): string {
  return speechLocales[normalizeLocale(locale) || 'en']
}

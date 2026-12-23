/** Bilingual content field shape (`{ zh, en }`) commonly projected by backend content APIs. */
export interface LocalizedField {
  zh?: string | null
  en?: string | null
}

function pick(value: string | null | undefined): string {
  if (typeof value !== 'string') return ''
  return value.trim().length > 0 ? value : ''
}

/**
 * Resolve a bilingual `{ zh, en }` content field for the active locale.
 *
 * - `zh*` locales prefer `zh`, falling back to `en`.
 * - Other locales prefer `en`, falling back to `zh`.
 * - Missing or empty (whitespace-only) values are treated as unavailable.
 */
export function resolveLocalizedField(field: LocalizedField | null | undefined, locale: string): string {
  if (!field) return ''
  const preferZh = String(locale || '').toLowerCase().startsWith('zh')
  const primary = preferZh ? field.zh : field.en
  const secondary = preferZh ? field.en : field.zh
  return pick(primary) || pick(secondary)
}

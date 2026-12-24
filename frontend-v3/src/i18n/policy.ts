import registry from '../../../src/localization/registry.json'
import { sourceFingerprint } from './fingerprint.mjs'
import type { AppLocale } from './index'

export { sourceFingerprint }

type DisplayPolicy = Partial<Record<AppLocale, { status: string }>>
type MessageTree = { [key: string]: string | MessageTree }

export function effectiveUiLocale(locale: AppLocale, policy: DisplayPolicy = registry): AppLocale {
  return policy[locale]?.status === 'paused' ? 'en' : locale
}

export function reviewedCatalog(
  english: MessageTree,
  translated: MessageTree,
  reviewed: Record<string, string>,
  prefix = '',
): MessageTree {
  const result: MessageTree = {}
  for (const [key, text] of Object.entries(translated)) {
    const source = english[key]
    if (typeof text === 'string' && typeof source === 'string') {
      if (text.trim() && reviewed[prefix + key] === sourceFingerprint(source)) {
        result[key] = text
      }
    } else if (text && source && typeof text === 'object' && typeof source === 'object') {
      const nested = reviewedCatalog(source, text, reviewed, `${prefix}${key}.`)
      if (Object.keys(nested).length) result[key] = nested
    }
  }
  return result
}

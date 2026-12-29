import { describe, expect, it } from 'vitest'
import { baseCompile } from '@intlify/message-compiler'
import { createI18n } from 'vue-i18n'
import zhCN from '@/i18n/locales/zh-CN.json'
import en from '@/i18n/locales/en.json'
import ja from '@/i18n/locales/ja.json'
import de from '@/i18n/locales/de.json'
import ru from '@/i18n/locales/ru.json'
import { i18n } from '@/i18n'

const LOCALES = { 'zh-CN': zhCN, en, ja, de, ru } as const

function collectMessageLeaves(node: unknown, prefix = ''): Array<[string, string]> {
  const out: Array<[string, string]> = []
  if (typeof node === 'string') {
    out.push([prefix, node])
    return out
  }
  if (node && typeof node === 'object' && !Array.isArray(node)) {
    for (const [key, value] of Object.entries(node as Record<string, unknown>)) {
      out.push(...collectMessageLeaves(value, prefix ? `${prefix}.${key}` : key))
    }
  }
  return out
}

describe('i18n message syntax', () => {
  for (const [locale, messages] of Object.entries(LOCALES)) {
    it(`compiles every ${locale} message (including nested keys) without linked-format errors`, () => {
      const broken: string[] = []
      for (const [key, value] of collectMessageLeaves(messages)) {
        try {
          baseCompile(value, {
            onError: (error) => { throw error },
          })
        } catch (error) {
          broken.push(`${key}: ${error instanceof Error ? error.message.split('\n')[0] : String(error)}`)
        }
      }
      expect(broken).toEqual([])
    })
  }

  it('falls back bidirectionally between en and zh-CN without exposing raw keys', () => {
    const testI18n = createI18n({
      legacy: false,
      locale: 'en',
      fallbackLocale: i18n.global.fallbackLocale.value as Record<string, string[]>,
      messages: {
        'zh-CN': { onlyZh: '仅中文文案' },
        en: { onlyEn: 'English only copy' },
        ja: {},
      },
    })
    testI18n.global.locale.value = 'en'
    expect(testI18n.global.t('onlyZh')).toBe('仅中文文案')
    testI18n.global.locale.value = 'zh-CN'
    expect(testI18n.global.t('onlyEn')).toBe('English only copy')
    testI18n.global.locale.value = 'ja'
    expect(testI18n.global.t('onlyEn')).toBe('English only copy')
    expect(testI18n.global.t('onlyZh')).toBe('仅中文文案')
  })
})

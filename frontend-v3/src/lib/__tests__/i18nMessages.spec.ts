import { describe, expect, it } from 'vitest'
import { baseCompile } from '@intlify/message-compiler'
import zhCN from '@/i18n/locales/zh-CN.json'
import en from '@/i18n/locales/en.json'
import ptBR from '@/i18n/locales/pt-BR.json'
import ja from '@/i18n/locales/ja.json'
import de from '@/i18n/locales/de.json'
import ru from '@/i18n/locales/ru.json'

const LOCALES = { 'zh-CN': zhCN, en, 'pt-BR': ptBR, ja, de, ru } as const

describe('i18n message syntax', () => {
  for (const [locale, messages] of Object.entries(LOCALES)) {
    it(`compiles every ${locale} message without linked-format errors`, () => {
      const broken: string[] = []
      for (const [key, value] of Object.entries(messages)) {
        if (typeof value !== 'string') continue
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
})

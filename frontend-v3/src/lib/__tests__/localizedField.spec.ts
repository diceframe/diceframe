import { describe, expect, it } from 'vitest'
import { resolveLocalizedField } from '@/lib/localizedField'

describe('resolveLocalizedField', () => {
  it('prefers zh for zh locales and falls back to en when zh is missing', () => {
    expect(resolveLocalizedField({ zh: '中文标题', en: 'English Title' }, 'zh-CN')).toBe('中文标题')
    expect(resolveLocalizedField({ zh: '中文标题', en: 'English Title' }, 'zh-TW')).toBe('中文标题')
    expect(resolveLocalizedField({ zh: '中文标题', en: 'English Title' }, 'ZH')).toBe('中文标题')
    expect(resolveLocalizedField({ zh: null, en: 'English Title' }, 'zh-CN')).toBe('English Title')
    expect(resolveLocalizedField({ zh: '', en: 'English Title' }, 'zh-CN')).toBe('English Title')
  })

  it('prefers en for non-zh locales and falls back to zh when en is missing', () => {
    expect(resolveLocalizedField({ zh: '中文标题', en: 'English Title' }, 'en')).toBe('English Title')
    expect(resolveLocalizedField({ zh: '中文标题', en: 'English Title' }, 'ja')).toBe('English Title')
    expect(resolveLocalizedField({ zh: '中文标题', en: 'English Title' }, 'de')).toBe('English Title')
    expect(resolveLocalizedField({ zh: '中文标题', en: 'English Title' }, 'ru')).toBe('English Title')
    expect(resolveLocalizedField({ zh: '中文标题', en: null }, 'en')).toBe('中文标题')
    expect(resolveLocalizedField({ zh: '中文标题', en: '' }, 'en')).toBe('中文标题')
  })

  it('treats empty and whitespace-only strings as missing', () => {
    expect(resolveLocalizedField({ zh: '   ', en: 'English Title' }, 'zh-CN')).toBe('English Title')
    expect(resolveLocalizedField({ zh: '中文标题', en: '   ' }, 'en')).toBe('中文标题')
    expect(resolveLocalizedField({ zh: '  ', en: '' }, 'zh-CN')).toBe('')
  })

  it('returns empty string for nullish or empty fields', () => {
    expect(resolveLocalizedField(null, 'zh-CN')).toBe('')
    expect(resolveLocalizedField(undefined, 'en')).toBe('')
    expect(resolveLocalizedField({}, 'zh-CN')).toBe('')
    expect(resolveLocalizedField({ zh: '', en: '' }, 'en')).toBe('')
  })

  it('tolerates missing or odd locale strings', () => {
    expect(resolveLocalizedField({ zh: '中文标题', en: 'English Title' }, '')).toBe('English Title')
    expect(resolveLocalizedField({ zh: '中文标题', en: 'English Title' }, 'ZH-cn')).toBe('中文标题')
  })
})

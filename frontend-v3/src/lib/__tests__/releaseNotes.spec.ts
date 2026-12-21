import { describe, expect, it } from 'vitest'
import { selectReleaseNotes } from '../releaseNotes'

const BILINGUAL = `# DiceFrame v4.0.0

## 中文
- 全新 V3 界面上线
- 性能大幅优化

## English
- Brand new V3 interface
- Significant performance improvements
`

describe('selectReleaseNotes', () => {
  it('returns only the Chinese section (with intro) for zh locales', () => {
    const res = selectReleaseNotes(BILINGUAL, 'zh-CN')
    expect(res.language).toBe('zh')
    expect(res.text).toContain('全新 V3 界面上线')
    expect(res.text).not.toContain('Brand new V3 interface')
  })

  it('returns only the English section for non-zh locales (en, ja, de, ru)', () => {
    for (const loc of ['en', 'ja', 'de', 'ru']) {
      const res = selectReleaseNotes(BILINGUAL, loc)
      expect(res.language).toBe('en')
      expect(res.text).toContain('Brand new V3 interface')
      expect(res.text).not.toContain('全新 V3 界面上线')
    }
  })

  it('uses content before ## English for zh locales when ## 中文 heading is omitted', () => {
    const implicitZh = `## 新增功能\n- 极速打包\n\n## English\n- Fast builds`
    const zhRes = selectReleaseNotes(implicitZh, 'zh-CN')
    expect(zhRes.language).toBe('zh')
    expect(zhRes.text).toContain('极速打包')
    expect(zhRes.text).not.toContain('Fast builds')

    const enRes = selectReleaseNotes(implicitZh, 'en')
    expect(enRes.language).toBe('en')
    expect(enRes.text).toContain('Fast builds')
  })

  it('falls back to raw text when no bilingual headings exist', () => {
    const plain = 'Hotfix release: fixed WebP asset fallback.'
    expect(selectReleaseNotes(plain, 'zh-CN')).toEqual({ language: 'raw', text: plain })
    expect(selectReleaseNotes(plain, 'en')).toEqual({ language: 'raw', text: plain })
    expect(selectReleaseNotes('', 'zh-CN')).toEqual({ language: 'raw', text: '' })
  })
})

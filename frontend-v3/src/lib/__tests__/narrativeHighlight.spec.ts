import { describe, expect, it } from 'vitest'
import { renderNarrativeMarkdown } from '../narrativeHighlight'
import { resolveNarrativeIndent } from '@/i18n'

describe('narrativeHighlight & locale typography', () => {
  it('resolves narrative paragraph indent declaratively with BCP-47 family fallback', () => {
    expect(resolveNarrativeIndent('zh-CN')).toBe('2em')
    expect(resolveNarrativeIndent('zh-TW')).toBe('2em')
    expect(resolveNarrativeIndent('ja')).toBe('1em')
    expect(resolveNarrativeIndent('ja-JP')).toBe('1em')
    expect(resolveNarrativeIndent('en')).toBe('0')
    expect(resolveNarrativeIndent('de')).toBe('0')
    expect(resolveNarrativeIndent('ru')).toBe('0')
    expect(resolveNarrativeIndent('fr-FR')).toBe('0')
  })

  it('annotates dialogue quotes, rolls, resource changes, cues and world entities without breaking code blocks', () => {
    const src = '引渡人哑声说：“写信的人留下一枚徽章。”\n\n请进行 1d20 检定，失败则 HP -5，线索指向灰潮渡口。\n\n`HP -5 "raw"`'
    const html = renderNarrativeMarkdown(src, {
      enabled: true,
      lore: { npc: ['引渡人'], place: ['灰潮渡口'] },
    })
    expect(html).toContain('df-kw-quote')
    expect(html).toContain('df-kw-roll')
    expect(html).toContain('df-kw-change')
    expect(html).toContain('df-kw-key')
    expect(html).toContain('df-kw-npc')
    expect(html).toContain('df-kw-place')
    expect(html).toContain('<code>HP -5 "raw"</code>')
  })

  it('returns plain sanitized markdown when highlight is disabled', () => {
    const html = renderNarrativeMarkdown('他说：“你好。”', { enabled: false })
    expect(html).not.toContain('df-kw-quote')
  })

  it('matches signed numeric resource deltas and enforces word boundaries for short ASCII entity names', () => {
    const html = renderNarrativeMarkdown('Always watch Al closely: +5 HP, -3 SAN, +20 gold.', {
      enabled: true,
      lore: { npc: ['Al'] },
    })
    expect(html).toContain('<span class="df-kw df-kw-change">+5 HP</span>')
    expect(html).toContain('<span class="df-kw df-kw-change">-3 SAN</span>')
    expect(html).toContain('<span class="df-kw df-kw-change">+20 gold</span>')
    expect(html).toContain('<span class="df-kw df-kw-npc">Al</span>')
    expect(html).toContain('Always')
    expect(html).not.toContain('<span class="df-kw df-kw-npc">Al</span>ways')
  })
})

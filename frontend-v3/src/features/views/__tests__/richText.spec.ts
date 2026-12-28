import { describe, expect, it } from 'vitest'
import { parseInline, parseRichText } from '../richText'

describe('views richText parser', () => {
  it('parses bold, italic and code tokens', () => {
    expect(parseInline('**bold** *italic* `code` plain')).toEqual([
      { type: 'bold', text: 'bold' },
      { type: 'text', text: ' ' },
      { type: 'italic', text: 'italic' },
      { type: 'text', text: ' ' },
      { type: 'code', text: 'code' },
      { type: 'text', text: ' plain' },
    ])
  })

  it('keeps markup-looking input as plain text tokens', () => {
    const tokens = parseInline('<script>alert(1)</script> {{ x }}')
    expect(tokens.every(token => token.type === 'text')).toBe(true)
    expect(tokens.map(token => token.text).join('')).toBe('<script>alert(1)</script> {{ x }}')
  })

  it('groups dash lines into list blocks and keeps paragraphs', () => {
    const blocks = parseRichText('Intro\n- one\n- **two**\n\nOutro')
    expect(blocks).toEqual([
      { kind: 'paragraph', tokens: [{ type: 'text', text: 'Intro' }] },
      {
        kind: 'list',
        items: [
          [{ type: 'text', text: 'one' }],
          [{ type: 'bold', text: 'two' }],
        ],
      },
      { kind: 'paragraph', tokens: [{ type: 'text', text: 'Outro' }] },
    ])
    expect(parseRichText('')).toEqual([])
  })
})

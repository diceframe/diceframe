/**
 * Restricted Markdown subset for the `rich_text` view component.
 *
 * Only `**bold**`, `*italic*`, `` `code` `` and `- ` list lines become typed
 * tokens; every other character (including `<`, `>`, `{`, `}`) stays plain
 * text. The renderer never uses `v-html`, so no markup can reach the DOM.
 */

export type RichTokenType = 'text' | 'bold' | 'italic' | 'code'

export interface RichToken {
  type: RichTokenType
  text: string
}

export type RichBlock =
  | { kind: 'paragraph'; tokens: RichToken[] }
  | { kind: 'list'; items: RichToken[][] }

const INLINE_RE = /(\*\*[^*\n]+\*\*|\*[^*\n]+\*|`[^`\n]+`)/g

export function parseInline(source: string): RichToken[] {
  const tokens: RichToken[] = []
  let lastIndex = 0
  const text = String(source ?? '')
  let match: RegExpExecArray | null
  INLINE_RE.lastIndex = 0
  while ((match = INLINE_RE.exec(text)) !== null) {
    if (match.index > lastIndex) {
      tokens.push({ type: 'text', text: text.slice(lastIndex, match.index) })
    }
    const chunk = match[0]
    if (chunk.startsWith('**') && chunk.endsWith('**')) {
      tokens.push({ type: 'bold', text: chunk.slice(2, -2) })
    } else if (chunk.startsWith('`') && chunk.endsWith('`')) {
      tokens.push({ type: 'code', text: chunk.slice(1, -1) })
    } else {
      tokens.push({ type: 'italic', text: chunk.slice(1, -1) })
    }
    lastIndex = match.index + chunk.length
  }
  if (lastIndex < text.length) {
    tokens.push({ type: 'text', text: text.slice(lastIndex) })
  }
  return tokens.filter(token => token.text.length > 0)
}

export function parseRichText(input: string): RichBlock[] {
  const lines = String(input ?? '').replace(/\r\n?/g, '\n').split('\n')
  const blocks: RichBlock[] = []
  let listItems: RichToken[][] = []
  const flushList = () => {
    if (listItems.length) {
      blocks.push({ kind: 'list', items: listItems })
      listItems = []
    }
  }
  for (const line of lines) {
    if (line.startsWith('- ')) {
      listItems.push(parseInline(line.slice(2)))
      continue
    }
    flushList()
    if (line.trim()) {
      blocks.push({ kind: 'paragraph', tokens: parseInline(line) })
    }
  }
  flushList()
  return blocks
}

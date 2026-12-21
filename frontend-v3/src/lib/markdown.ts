import DOMPurify from 'dompurify'
import { marked } from 'marked'

marked.setOptions({
  breaks: true,
  gfm: true,
})

const FORBID_TAGS = ['form', 'input', 'button', 'textarea', 'select', 'option']
const FORBID_ATTR = ['style']

let linkHookRegistered = false
function ensureLinkHook() {
  if (linkHookRegistered) return
  linkHookRegistered = true
  DOMPurify.addHook('afterSanitizeAttributes', (node) => {
    if (node.tagName === 'A' && /^https?:/i.test(node.getAttribute('href') || '')) {
      node.setAttribute('target', '_blank')
      node.setAttribute('rel', 'noopener noreferrer')
    }
  })
}

export interface RenderMarkdownOptions {
  /** Keep `<img>` tags; disable for third-party release notes to avoid tracking pixels. */
  images?: boolean
}

export function renderMarkdown(source: string | undefined | null, options: RenderMarkdownOptions = {}): string {
  const raw = String(source || '').trim()
  if (!raw) return ''
  ensureLinkHook()
  const html = marked.parse(raw, { async: false }) as string
  return DOMPurify.sanitize(html, {
    FORBID_TAGS: options.images === false ? [...FORBID_TAGS, 'img'] : FORBID_TAGS,
    FORBID_ATTR,
  })
}

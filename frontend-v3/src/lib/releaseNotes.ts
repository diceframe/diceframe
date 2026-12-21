/**
 * Locale-aware selector for bilingual GitHub Release notes (`## 中文` / `## English`).
 *
 * - zh* UI: prefers the Chinese section (or content before `## English`), falling back to English or raw text.
 * - Other UIs (en/ja/de/ru): prefers the English section, falling back to raw text.
 * - Never returns an empty string when input contains non-whitespace content.
 */

export type ReleaseNotesLanguage = 'zh' | 'en' | 'raw'

export interface ReleaseNotesSelection {
  language: ReleaseNotesLanguage
  text: string
}

const ZH_HEADING = /^##\s*(?:中文|chinese|更新日志)\s*$/i
const EN_HEADING = /^##\s*(?:english|changelog)\s*$/i

interface ReleaseSection {
  heading: string
  body: string
}

function splitSections(markdown: string): { intro: string; sections: ReleaseSection[] } {
  const lines = markdown.split(/\r?\n/)
  const intro: string[] = []
  const sections: ReleaseSection[] = []
  let current: ReleaseSection | null = null
  for (const line of lines) {
    const heading = /^##\s+(.+?)\s*$/.exec(line)
    if (heading) {
      if (current) sections.push(current)
      current = { heading: heading[1], body: '' }
      continue
    }
    if (current) current.body += (current.body ? '\n' : '') + line
    else intro.push(line)
  }
  if (current) sections.push(current)
  return {
    intro: intro.join('\n').trim(),
    sections,
  }
}

function isZhLocale(locale: string): boolean {
  return String(locale || '').toLowerCase().startsWith('zh')
}

function contentBeforeEnglish(raw: string): string {
  const lines = raw.split('\n')
  const index = lines.findIndex(line => EN_HEADING.test(line))
  if (index < 0) return ''
  const before = lines.slice(0, index)
  if (!before.some(line => /^##\s+\S/.test(line))) return ''
  return before.join('\n').trim()
}

export function selectReleaseNotes(body: string | null | undefined, locale: string): ReleaseNotesSelection {
  const raw = String(body ?? '').replace(/\r\n/g, '\n').trim()
  if (!raw) return { language: 'raw', text: '' }

  const { intro, sections } = splitSections(raw)
  const zh = sections.find(section => ZH_HEADING.test(`## ${section.heading}`))
  const en = sections.find(section => EN_HEADING.test(`## ${section.heading}`))

  if (isZhLocale(locale)) {
    if (zh) {
      const head = intro ? `${intro}\n\n` : ''
      return { language: 'zh', text: `${head}## ${zh.heading}${zh.body ? `\n${zh.body.trim()}` : ''}`.trim() }
    }
    const preEnglish = contentBeforeEnglish(raw)
    if (preEnglish) return { language: 'zh', text: preEnglish }
    if (en) return { language: 'en', text: `## ${en.heading}${en.body ? `\n${en.body.trim()}` : ''}`.trim() }
    return { language: 'raw', text: raw }
  }

  if (en) return { language: 'en', text: `## ${en.heading}${en.body ? `\n${en.body.trim()}` : ''}`.trim() }
  return { language: 'raw', text: raw }
}

/** Manuscript structure derived from Markdown headings (parse_script conventions). */

export type ManuscriptSection = {
  /** 0 = preamble before the first heading, 1 = title, 2 = chapter, 3 = scene. */
  level: 0 | 1 | 2 | 3
  title: string
  /** 0-based inclusive line range inside the source. */
  start: number
  end: number
}

const HEADING = /^(#{1,3})\s+(.*)$/

export function parseSections(text: string): ManuscriptSection[] {
  const lines = text.split('\n')
  const sections: ManuscriptSection[] = []
  let level: ManuscriptSection['level'] = 0
  let title = ''
  let start = 0
  lines.forEach((line, index) => {
    const match = HEADING.exec(line.trim())
    if (!match) return
    sections.push({ level, title, start, end: index - 1 })
    level = Math.min(3, match[1].length) as 1 | 2 | 3
    title = match[2].trim()
    start = index
  })
  sections.push({ level, title, start, end: lines.length - 1 })
  return sections.filter(section => section.end >= section.start)
}

export function manuscriptPaths(files: Record<string, string>): string[] {
  return Object.keys(files)
    .filter(path => path.startsWith('manuscript/') && path.toLowerCase().endsWith('.md'))
    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }))
}

export function manuscriptTitle(path: string): string {
  const parts = path.split('/')
  return (parts[parts.length - 1] || path).replace(/\.md$/i, '')
}

export function manuscriptDirectory(path: string): string {
  const parts = path.split('/')
  parts.pop()
  return parts.slice(1).join('/') || '.'
}
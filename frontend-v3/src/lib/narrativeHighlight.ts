import { ref } from 'vue'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { renderMarkdown, type RenderMarkdownOptions } from './markdown'

export interface NarrativeLoreIndex {
  npc?: string[]
  place?: string[]
  item?: string[]
  faction?: string[]
}

export interface NarrativeHighlightOptions extends RenderMarkdownOptions {
  enabled?: boolean
  lore?: NarrativeLoreIndex
}

const STORAGE_KEY = 'df_v3_narrative_highlight'

function readInitialEnabled(): boolean {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (raw === '0' || raw === 'false') return false
  } catch { /* ignore */ }
  return true
}

const narrativeHighlightEnabled = ref<boolean>(readInitialEnabled())

export function useNarrativeHighlightPref() {
  function setEnabled(next: boolean) {
    narrativeHighlightEnabled.value = Boolean(next)
    try {
      localStorage.setItem(STORAGE_KEY, next ? '1' : '0')
    } catch { /* ignore */ }
  }
  return {
    enabled: narrativeHighlightEnabled,
    setEnabled,
  }
}

export function buildNarrativeLore(
  game?: GameDetail | null,
  players?: PlayerSeat[],
  npcs?: Array<Record<string, unknown>>,
): NarrativeLoreIndex {
  const npcSet = new Set<string>()
  const placeSet = new Set<string>()

  for (const p of players || []) {
    const name = String(p.character_name || p.name || '').trim()
    if (name.length >= 2) npcSet.add(name)
  }
  for (const n of npcs || []) {
    const name = String(n.character_name || n.name || '').trim()
    if (name.length >= 2) npcSet.add(name)
  }
  for (const b of game?.bonds || []) {
    const name = String(b.subject || b.name || '').trim()
    if (name.length >= 2) npcSet.add(name)
  }
  const scene = String(game?.scene || '').trim()
  if (scene.length >= 2 && scene.length <= 24) placeSet.add(scene)

  return {
    npc: Array.from(npcSet),
    place: Array.from(placeSet),
  }
}

interface HighlightMatch {
  start: number
  end: number
  cls: string
  priority: number
}

const SKIP_TAGS = new Set(['CODE', 'PRE', 'A', 'KBD', 'SCRIPT', 'STYLE', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6'])

// International dialogue quotes (CJK corner quotes, curly/straight quotes, German, French/Russian guillemets)
const QUOTE_PATTERNS: RegExp[] = [
  /「[^」]{1,180}」/g,
  /『[^』]{1,180}』/g,
  /“[^”]{1,180}”/g,
  /„[^“]{1,180}“/g,
  /«[^»]{1,180}»/g,
  /"[^"\n]{2,140}"/g,
]

const ROLL_RE = /(?:\b\d*d\d+(?:\s*[+-]\s*\d+)?\b|\bDC\s*\d+\b|难度\s*\d+|检定|掷骰|大成功|大失败|优势|劣势|\b(?:critical success|critical failure|advantage|disadvantage|saving throw|ability check|skill check)\b|クリティカル|ファンブル|有利|不利|\b(?:Rettungswurf|Fertigkeitsprobe|Vorteil|Nachteil)\b|критический успех|критический провал|преимущество|помеха)/gi

const CHANGE_RE = /(?:(?:HP|MP|SAN|XP|SP|AC|生命值?|理智值?|魔力|金币|经验值?|gold|sanity|mana|hp|mp|xp)\s*[+-]\s*\d+|(?<![\w])[+-]\d+\s*(?:HP|MP|SAN|XP|gp|sp|cp|gold)\b)/gi

const KEY_RE = /(?:线索|秘密|弱点|陷阱|谜题|关键物品|危险|警告|代价|悬赏|\b(?:clue|secret|weakness|trap|puzzle|key item|warning|bounty)\b|手がかり|弱点|罠|謎|警告|\b(?:Hinweis|Geheimnis|Schwäche|Falle|Rätsel|Warnung)\b|улика|тайна|слабость|ловушка|загадка|предупреждение)/gi

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function collectRegex(text: string, re: RegExp, cls: string, priority: number, out: HighlightMatch[]): void {
  re.lastIndex = 0
  let m: RegExpExecArray | null
  while ((m = re.exec(text)) !== null) {
    if (m[0].length === 0) break
    out.push({ start: m.index, end: m.index + m[0].length, cls, priority })
  }
}

const ASCII_WORD_TERM_RE = /^[A-Za-z0-9_ ]+$/

function collectLore(text: string, terms: string[] | undefined, cls: string, priority: number, out: HighlightMatch[]): void {
  if (!terms?.length) return
  for (const term of terms) {
    if (term.length < 2) continue
    const escaped = escapeRegExp(term)
    const pattern = ASCII_WORD_TERM_RE.test(term)
      ? `(?<![A-Za-z0-9_])${escaped}(?![A-Za-z0-9_])`
      : escaped
    const re = new RegExp(pattern, 'g')
    collectRegex(text, re, cls, priority, out)
  }
}

function resolveMatches(matches: HighlightMatch[]): HighlightMatch[] {
  if (matches.length <= 1) return matches
  matches.sort((a, b) =>
    a.start !== b.start
      ? a.start - b.start
      : b.priority !== a.priority
        ? b.priority - a.priority
        : (b.end - b.start) - (a.end - a.start),
  )
  const accepted: HighlightMatch[] = []
  for (const cur of matches) {
    const overlapIdx = accepted.findIndex(item => cur.start < item.end && cur.end > item.start)
    if (overlapIdx >= 0) {
      const existing = accepted[overlapIdx]!
      if (cur.priority > existing.priority || (cur.priority === existing.priority && (cur.end - cur.start) > (existing.end - existing.start))) {
        accepted[overlapIdx] = cur
      }
    } else {
      accepted.push(cur)
    }
  }
  accepted.sort((a, b) => a.start - b.start)
  return accepted
}

function annotateTextNode(doc: Document, node: Text, lore?: NarrativeLoreIndex): void {
  const raw = node.nodeValue || ''
  if (!raw.trim()) return
  const matches: HighlightMatch[] = []
  for (const re of QUOTE_PATTERNS) collectRegex(raw, re, 'df-kw df-kw-quote', 9, matches)
  collectRegex(raw, ROLL_RE, 'df-kw df-kw-roll', 8, matches)
  collectRegex(raw, CHANGE_RE, 'df-kw df-kw-change', 7, matches)
  collectRegex(raw, KEY_RE, 'df-kw df-kw-key', 6, matches)
  collectLore(raw, lore?.npc, 'df-kw df-kw-npc', 5, matches)
  collectLore(raw, lore?.place, 'df-kw df-kw-place', 4, matches)
  collectLore(raw, lore?.item, 'df-kw df-kw-item', 4, matches)
  collectLore(raw, lore?.faction, 'df-kw df-kw-faction', 4, matches)

  const resolved = resolveMatches(matches)
  if (!resolved.length) return

  const frag = doc.createDocumentFragment()
  let pos = 0
  for (const hit of resolved) {
    if (hit.start < pos) continue
    if (hit.start > pos) {
      frag.appendChild(doc.createTextNode(raw.slice(pos, hit.start)))
    }
    const span = doc.createElement('span')
    span.className = hit.cls
    span.textContent = raw.slice(hit.start, hit.end)
    frag.appendChild(span)
    pos = hit.end
  }
  if (pos < raw.length) {
    frag.appendChild(doc.createTextNode(raw.slice(pos)))
  }
  node.parentNode?.replaceChild(frag, node)
}

function walkAndAnnotate(doc: Document, root: Node, lore?: NarrativeLoreIndex): void {
  const children = Array.from(root.childNodes)
  for (const child of children) {
    if (child.nodeType === 3) {
      annotateTextNode(doc, child as Text, lore)
    } else if (child.nodeType === 1) {
      const el = child as Element
      if (SKIP_TAGS.has(el.tagName) || el.classList.contains('df-kw')) continue
      walkAndAnnotate(doc, el, lore)
    }
  }
}

export function renderNarrativeMarkdown(
  source: string | undefined | null,
  options: NarrativeHighlightOptions = {},
): string {
  const html = renderMarkdown(source, options)
  const shouldHighlight = options.enabled ?? narrativeHighlightEnabled.value
  if (!html || !shouldHighlight || typeof document === 'undefined') return html
  const template = document.createElement('template')
  template.innerHTML = html
  walkAndAnnotate(document, template.content, options.lore)
  return template.innerHTML
}

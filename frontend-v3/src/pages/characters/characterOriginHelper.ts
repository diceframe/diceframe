import { rollDiceFormula } from './characterSchemaHelper'

/** Parse a roll-range key like "1-5", "6–10" (en dash), "2–3", or "10". */
function parseRollRange(key: string): [number, number] | null {
  const ranged = /^\s*(\d+)\s*[-–]\s*(\d+)\s*$/.exec(key)
  if (ranged) return [Number(ranged[1]), Number(ranged[2])]
  const single = /^\s*(\d+)\s*$/.exec(key)
  if (single) return [Number(single[1]), Number(single[1])]
  return null
}

/** Look up a value in a d10 band table ({"1-5": 2, "6-10": 3}) by roll. */
export function rollInBand(
  band: Record<string, number> | null | undefined, roll: number,
): number | null {
  if (!band) return null
  for (const [key, value] of Object.entries(band)) {
    const range = parseRollRange(String(key))
    if (range && roll >= range[0] && roll <= range[1]) return Number(value)
  }
  return null
}

/** A choice embedded in a tile's prose (birthright grant, lure effect, trait,
 *  motivation effect): enumerated options, or free text when the book leaves
 *  the pick to the table ("defined by player and GM"). */
export interface TileChoice {
  label: string
  options: string[]
  freeText?: boolean
  /** Flat bonus for "increase one Characteristic of choice by +3" style picks. */
  bonus?: number
}

/** A recorded choice pick: what was asked, what was chosen, and the mechanical
 *  delta when the pick applies to an attribute. */
export interface ChoiceRecord {
  label: string
  pick: string
  key?: string
  delta?: number
}

const CHOICE_MARKER_SRC = "\\s*\\((?:choose one|player's choice|choice)\\)"
const CHOICE_MARKER = new RegExp(CHOICE_MARKER_SRC, 'i')
const CHOICE_MARKER_ALL = new RegExp(CHOICE_MARKER_SRC, 'gi')

/** Extract the choices embedded in a tile's prose. Patterns (the v0.2
 *  extraction marks them consistently):
 *  - enumerated list "(A, B, C, …)" → options (Supremely Connected's Peers)
 *  - binary "A or B (choice)" → options ("or" must sit OUTSIDE parens —
 *    Vendetta's "(rival noble house or powerful group)" is description)
 *  - "Characteristic of choice … by +3" → attribute names + bonus
 *  - a marker (or "defined by player and GM") with nothing enumerable → free text
 *  Semicolons and spaced " + " split independent grants; each yields at most
 *  one choice. An em-dash trait name rides along in every label. */
export function parseTileChoices(text: string, attrNames: string[] = []): TileChoice[] {
  const raw = String(text ?? '').trim()
  if (!raw) return []
  const dashIdx = raw.indexOf('—')
  const namePart = dashIdx >= 0 ? raw.slice(0, dashIdx).trim() : ''
  const desc = dashIdx >= 0 ? raw.slice(dashIdx + 1).trim() : raw
  const segments = desc.split(/;\s*|\s\+\s/).map(s => s.trim()).filter(Boolean)
  const out: TileChoice[] = []
  const withName = (label: string) => (namePart ? `${namePart} — ${label}` : label)
  for (const seg of segments) {
    const outside = seg.replace(/\([^()]*\)/g, ' ')
    const hasMarker = CHOICE_MARKER.test(seg) || /\bof choice\b/i.test(seg) || /defined by player and gm/i.test(seg)
    const hasOutsideOr = /\s+or\s+/i.test(outside)
    const groups = [...seg.matchAll(/\(([^()]+)\)/g)].map(m => m[1])
    const listItems = groups.map(g => g.split(/\s*,\s*/)).find(items => items.filter(Boolean).length >= 2)
    if (!hasMarker && !hasOutsideOr && !listItems) continue
    // A) "increase one Characteristic of choice by +3"
    if (/characteristic of choice/i.test(seg) && attrNames.length) {
      const bonusMatch = /([+−–-])\s*(\d+)/.exec(seg)
      const sign = bonusMatch && bonusMatch[1] !== '+' ? -1 : 1
      const bonus = bonusMatch ? sign * Number(bonusMatch[2]) : 3
      out.push({
        label: withName(seg.replace(CHOICE_MARKER_ALL, '').replace(/\s*of choice\b/i, '').trim() || seg),
        options: [...attrNames],
        bonus,
      })
      continue
    }
    // B) enumerated list "(A, B, C, …)"
    if (listItems) {
      const options = listItems.map(s => s.replace(/^or\s+/i, '').trim()).filter(Boolean)
      out.push({
        label: withName(seg.replace(/\([^()]+\)/g, '').replace(CHOICE_MARKER_ALL, '').trim() || seg),
        options,
      })
      continue
    }
    // C) binary "A or B" — only when the "or" sits outside parens
    if (hasOutsideOr) {
      const cleaned = seg.replace(CHOICE_MARKER_ALL, '').trim()
      const options = cleaned.split(/\s+or\s+/i).map(s => s.trim()).filter(Boolean)
      if (options.length >= 2) {
        out.push({ label: withName(cleaned), options })
        continue
      }
    }
    // D) marker / table-defined → free text
    if (hasMarker) {
      out.push({ label: withName(seg.replace(CHOICE_MARKER_ALL, '').trim() || seg), options: [], freeText: true })
    }
  }
  return out
}

/** Adjacent tiles on the Origin Path chart: the same tile or an immediately
 *  neighboring one (list order proxies the printed columns — every row carries
 *  six tiles in print order). `prevIndex == null` = the starting row (free). */
export function originAdjacent(prevIndex: number | null | undefined, nextIndex: number): boolean {
  if (prevIndex === null || prevIndex === undefined) return true
  return Math.abs(prevIndex - nextIndex) <= 1
}

/** Source matching for chart modifiers: every "/"- or paren-split token of the
 *  source must appear in one of the picked origin strings ("Tainted/Insane"
 *  requires both tokens; "Fortune (Motivation)" reduces to "Fortune"). */
export function originSourceMatches(source: string, picked: string[]): boolean {
  const primary = String(source).split(' (')[0]
  const tokens = primary.split('/').map(t => t.trim().toLowerCase()).filter(Boolean)
  if (!tokens.length) return false
  return tokens.every(tok => picked.some(p => p.toLowerCase().includes(tok)))
}

/** Starting Wounds = 2×Toughness Bonus (the hp_formula's floor(t/10) doubled)
 *  + the home-world modifier roll ("1d5+2" etc.) + 1 for Endurance motivation.
 *  Mirrors the template's wounds_composition text. */
export function startingWounds(
  toughness: number, woundsModifier: string | undefined, endurance: boolean,
): { base: number; modifier: number; total: number } {
  const base = 2 * Math.max(0, Math.floor((Number(toughness) || 0) / 10))
  const modifier = woundsModifier ? (rollDiceFormula(woundsModifier) ?? 0) : 0
  return { base, modifier, total: base + modifier + (endurance ? 1 : 0) }
}

/** Profit Factor: d10 table row (rolls "1", "2–3", …) + modifier deltas whose
 *  sources match the picked origins. */
export function profitFactorRoll(
  table: Array<Record<string, unknown>> | null | undefined,
  modifiers: Array<Record<string, unknown>> | null | undefined,
  picked: string[],
  roll: number,
): { profit_factor: number; ship_points: number | null; reading: string; delta: number } | null {
  if (!table?.length) return null
  for (const row of table) {
    const range = parseRollRange(String(row.roll ?? ''))
    if (!range || roll < range[0] || roll > range[1]) continue
    const delta = (modifiers ?? [])
      .filter(m => originSourceMatches(String(m.source ?? ''), picked))
      .reduce((acc, m) => acc + Number(m.delta ?? 0), 0)
    const sp = row.ship_points
    return {
      profit_factor: Number(row.profit_factor ?? 0),
      ship_points: sp == null ? null : Number(sp),
      reading: String(row.reading ?? ''),
      delta,
    }
  }
  return null
}

/** Heirloom: d100 table ("01–20" etc.) → item description. */
export function heirloomRoll(
  table: Array<Record<string, unknown>> | null | undefined, roll: number,
): string | null {
  if (!table?.length) return null
  for (const row of table) {
    const range = parseRollRange(String(row.roll ?? ''))
    if (range && roll >= range[0] && roll <= range[1]) return String(row.item ?? '')
  }
  return null
}

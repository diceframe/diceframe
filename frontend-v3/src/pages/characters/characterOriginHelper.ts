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

/** Resolve the Origin Path chart: empty when no home worlds are declared
 *  (the trace UI stays hidden for rulesets without an Origin Path). */
export function resolveOriginChart(
  op: Record<string, unknown> | undefined | null,
): Record<string, unknown> {
  const chart = (op ?? {}) as Record<string, unknown>
  return Array.isArray(chart.home_worlds) && chart.home_worlds.length ? chart : {}
}

/** Flatten the Lure of the Void row into "Entry: Option" picks. Each pick
 *  carries the option's own grants (the entry-level grants are the union of
 *  every option, so only the picked option's grants apply). */
export function buildLureOptions(
  chart: Record<string, unknown>,
): Array<Record<string, unknown>> {
  const out: Array<Record<string, unknown>> = []
  ;((chart.lure_of_the_void ?? []) as Array<Record<string, unknown>>).forEach((entry, nameIdx) => {
    for (const opt of (entry.options ?? []) as Array<Record<string, unknown>>) {
      out.push({
        label: `${String(entry.name ?? '')}: ${String(opt.option ?? '')}`,
        effect: String(opt.effect ?? ''),
        grants: opt.grants || [],
        nameIdx,
      })
    }
  })
  return out
}

/** Birthright select hint: template grants are arrays now; older fixtures
 *  may still use a plain string. */
export function birthrightHint(b: Record<string, unknown>): string {
  if (typeof b.grants === 'string') return b.grants
  if (Array.isArray(b.grants)) {
    return (b.grants as Array<Record<string, unknown>>)
      .map(g => String(g.label ?? g.type)).join(', ')
  }
  return ''
}

/** The home world's "pulls toward" careers as a display string. */
export function homeWorldPulls(hw: Record<string, unknown> | undefined): string {
  const pulls = hw?.pulls_toward
  return Array.isArray(pulls) ? pulls.map(String).join(', ') : ''
}

/** Traits issued by the picked home world and trial. */
export function originTraitsFor(
  homeWorlds: Array<Record<string, unknown>>, selHome: string,
  trials: Array<Record<string, unknown>>, selTrials: string,
): string[] {
  const out: string[] = []
  const hw = homeWorlds.find(h => h.name === selHome)
  for (const t of ((hw?.traits ?? []) as unknown[])) out.push(String(t))
  const tr = trials.find(x => x.name === selTrials)
  for (const t of ((tr?.traits ?? []) as unknown[])) out.push(String(t))
  return out
}

/** Career row (chart row 6) constrained to tiles adjacent to the Motivation
 *  pick. The book's chart is offset BY DESIGN: the GRID (every career but the
 *  last — Rogue Trader sits in a column of its own) scales onto the motivation
 *  row (endpoint-anchored, ±1 = the tile directly below plus same-row
 *  neighbours), and the own-column career connects from the FINAL motivation
 *  (Prestige) alone. GM variants lift the constraint entirely. */
export function adjacentCareersFor(
  order: string[], nMotiv: number, motivIdx: number | null, gmVariants: boolean,
): string[] {
  if (motivIdx === null || gmVariants) return []
  const grid = order.slice(0, -1)
  const ownColumn = order[order.length - 1]
  const nGrid = grid.length
  const center = nMotiv > 1 ? (motivIdx * (nGrid - 1)) / (nMotiv - 1) : motivIdx
  const adj = grid.filter((_, i) => Math.abs(i - center) <= 1)
  if (motivIdx === nMotiv - 1 && ownColumn) adj.push(ownColumn)
  return adj
}

/** Generate default ship stats from the profit factor table result.
 *
 * The RT Core Rulebook's Profit Factor table (pp. 398-399) issues a ship
 * classification + ship points during character creation. This builds a
 * starter ship record so the character inherits a ship automatically instead
 * of requiring manual entry. Fields map as follows:
 *  - ship_points → hull integrity + space/power budget
 *  - reading     → supplemental components / ship description
 *  - Other stats → sensible defaults for a starting vessel
 */
export function generateDefaultShip(pf: {
  profit_factor: number
  ship_points: number | null
  reading: string
  delta: number
}): Record<string, unknown> {
  const sp = pf.ship_points ?? 50
  const hullIntegrity = Math.max(20, Math.min(120, sp * 2))
  const spacePower = Math.max(10, Math.min(80, sp))

  // Ship class based on ship points
  const shipClass =
    sp <= 35 ? 'Escort'
    : sp <= 45 ? 'Light Cruiser'
    : sp <= 55 ? 'Cruiser'
    : sp <= 65 ? 'Heavy Cruiser'
    : 'Grand Cruiser'

  return {
    name: pf.reading || 'Unnamed Vessel',
    class: shipClass,
    turret_rating: '',
    hull: 'Standard Hull',
    shields: '0',
    speed: '4',
    armour: '6',
    manoeuvrability: '2',
    detection: '25',
    hull_integrity_total: hullIntegrity,
    hull_integrity_current: hullIntegrity,
    crew_percent: 100,
    morale: 50,
    space_available: spacePower,
    power_available: spacePower,
    space_used: 0,
    power_used: 0,
    supplemental_components: pf.reading || '',
    complications_past_history: '',
    weapon_capacity: {
      dorsal: { current: 0, maximum: sp <= 35 ? 1 : 2 },
      prow: { current: 0, maximum: 2 },
      keel: { current: 0, maximum: 0 },
      port: { current: 0, maximum: 1 },
      starboard: { current: 0, maximum: 1 },
    },
    weapons: [],
  }
}

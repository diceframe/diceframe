import type { CharacterSheet, GameDetail, PlayerSeat } from '@/api/types'
import { englishAttrKey, localizeAttrKey } from '@/lib/ruleDisplay'

export interface DossierFact {
  key: string
  label: string
  icon: 'shield' | 'zap' | 'move' | 'coins'
  value: string | number
  unit?: string
  gold?: boolean
}

export interface DossierResource {
  key: string
  label: string
  current: number
  max: number
  colorVar: string
  wide: boolean
}

export interface DossierAttr {
  key: string
  label: string
  localizedLabel: string
  englishLabel: string
  value: number
  modifier?: number
  percent: number
  prime: boolean
}

export interface DossierAttrOptions {
  ruleAttrs?: Record<string, unknown> | Array<Record<string, unknown>>
  preferEnglish?: boolean
  locale?: string
}

const RESOURCE_PALETTE = ['var(--info)', 'var(--accent)', 'var(--success)', 'var(--warning)']

export function clampPercent(cur: number, max: number): number {
  if (!Number.isFinite(max) || max <= 0) return 100
  return Math.max(0, Math.min(100, Math.round((cur / max) * 100)))
}

export function hpToneClass(cur: number, max: number): 'tone-low' | 'tone-mid' | 'tone-high' {
  const p = clampPercent(cur, max)
  if (p <= 25) return 'tone-low'
  if (p <= 55) return 'tone-mid'
  return 'tone-high'
}

export function resolveServerLevel(player: PlayerSeat, game: GameDetail): number | null {
  const summaryLvl = game.table_surface?.actor_summaries?.[player.user_id]?.level
  if (typeof summaryLvl === 'number' && Number.isFinite(summaryLvl) && summaryLvl > 0) return summaryLvl
  const sheet = (player.character_sheet || {}) as Record<string, unknown>
  const rsChar = sheet.ruleset_character as Record<string, unknown> | undefined
  const prog = rsChar?.progression as Record<string, unknown> | undefined
  const raw = prog?.level ?? sheet.level
  if (typeof raw === 'number' && Number.isFinite(raw) && raw > 0) return raw
  return null
}

function readNum(v: unknown): number | null {
  if (typeof v === 'number' && Number.isFinite(v)) return v
  if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))) return Number(v)
  return null
}

const RESOURCE_LABEL_I18N: Record<string, string> = {
  sanity: 'attrSan',
  san: 'attrSan',
  luck: 'attrLuck',
  humanity: 'resourceHumanity',
  cyberware_load: 'resourceCyberwareLoad',
  heat: 'resourceHeat',
  qi: 'resourceQi',
}

export function localizeResourceLabel(
  key: string,
  fallbackLabel: string,
  t?: (key: string) => string,
): string {
  const i18nKey = RESOURCE_LABEL_I18N[String(key || '').trim().toLowerCase()]
  if (t && i18nKey) {
    const translated = t(i18nKey)
    if (translated && translated !== i18nKey) return translated
  }
  return fallbackLabel
}

export function resolveCurrencyLabel(
  currency: Record<string, unknown> | null | undefined,
  game: GameDetail,
  t: (key: string) => string,
): string {
  const rawGame = game as Record<string, unknown>
  const ruleMeta = (rawGame.rule_meta && typeof rawGame.rule_meta === 'object' ? rawGame.rule_meta : null) as Record<string, unknown> | null
  const uiSchema = (ruleMeta?.ui_schema && typeof ruleMeta.ui_schema === 'object' ? ruleMeta.ui_schema : null) as Record<string, unknown> | null
  const currencySystem = (ruleMeta?.currency_system && typeof ruleMeta.currency_system === 'object' ? ruleMeta.currency_system : null) as Record<string, unknown> | null
  const candidates = [
    currency?.label,
    currency?.name,
    currency?.unit,
    ruleMeta?.currency_name,
    ruleMeta?.currency,
    uiSchema?.currency_label,
    rawGame.currency_name,
    currencySystem?.name,
  ]
  for (const candidate of candidates) {
    if (typeof candidate === 'string' && candidate.trim()) return candidate.trim()
  }
  return t('currencyGold')
}

export function buildDossierFacts(
  player: PlayerSeat,
  game: GameDetail,
  t: (key: string) => string,
): DossierFact[] {
  const sheet = (player.character_sheet || {}) as Record<string, unknown>
  const rsChar = sheet.ruleset_character as Record<string, unknown> | undefined
  const derived = (rsChar?.derived && typeof rsChar.derived === 'object' ? rsChar.derived : {}) as Record<string, unknown>
  const facts: DossierFact[] = []

  const ac = readNum(sheet.ac ?? sheet.armor_class ?? derived.ac ?? derived.armor_class)
  if (ac !== null) {
    facts.push({ key: 'ac', label: t('dossierDefense'), icon: 'shield', value: ac })
  }

  const initVal = sheet.initiative ?? derived.initiative
  const initNum = readNum(initVal)
  if (initNum !== null) {
    facts.push({
      key: 'initiative',
      label: t('dossierInitiative'),
      icon: 'zap',
      value: initNum > 0 ? `+${initNum}` : String(initNum),
    })
  } else if (typeof initVal === 'string' && initVal.trim()) {
    facts.push({ key: 'initiative', label: t('dossierInitiative'), icon: 'zap', value: initVal.trim() })
  }

  const speedVal = sheet.speed ?? sheet.move ?? derived.speed ?? derived.move
  const speedNum = readNum(speedVal)
  if (speedNum !== null) {
    facts.push({ key: 'speed', label: t('dossierSpeed'), icon: 'move', value: speedNum })
  } else if (typeof speedVal === 'string' && speedVal.trim()) {
    facts.push({ key: 'speed', label: t('dossierSpeed'), icon: 'move', value: speedVal.trim() })
  }

  const currObj = (sheet.currency && typeof sheet.currency === 'object' ? sheet.currency : null) as Record<string, unknown> | null
  const currencyAmount = readNum(currObj?.amount ?? sheet.gold)
  if (currencyAmount !== null) {
    facts.push({ key: 'currency', label: resolveCurrencyLabel(currObj, game, t), icon: 'coins', value: currencyAmount, gold: true })
  }

  // Fill any additional server-projected summary_stats (e.g., CoC damage bonus / build) if not already covered.
  const summaryStats = game.table_surface?.actor_summaries?.[player.user_id]?.summary_stats || []
  const attrKeys = new Set(Object.keys((sheet.attributes && typeof sheet.attributes === 'object' ? sheet.attributes : {}) as Record<string, unknown>))
  const seen = new Set(facts.map(f => f.key))
  for (const stat of summaryStats) {
    if (facts.length >= 4) break
    const sk = String(stat.key || '').toLowerCase()
    if (!sk || seen.has(sk) || attrKeys.has(stat.key) || sk === 'hp' || sk === 'armor_class') continue
    const icon = sk.includes('move') || sk.includes('speed') ? 'move' : sk.includes('ac') || sk.includes('def') ? 'shield' : 'zap'
    facts.push({ key: sk, label: localizeResourceLabel(String(stat.key || sk), stat.label, t), icon, value: stat.value })
    seen.add(sk)
  }

  return facts.slice(0, 4)
}

export function buildDossierResources(player: PlayerSeat, game: GameDetail, t?: (key: string) => string): DossierResource[] {
  const sheet = (player.character_sheet || {}) as CharacterSheet
  const hasPrimaryHp = Boolean(sheet.max_hp && Number(sheet.max_hp) > 0)
  const chips = game.table_surface?.actor_summaries?.[player.user_id]?.resource_chips || []
  const chipLabelMap = new Map(chips.map(c => [c.key.toLowerCase(), c.label]))

  const rawEntries: Array<{ key: string; label: string; current: number; max: number }> = []
  const seen = new Set<string>()

  if (sheet.resources && typeof sheet.resources === 'object') {
    for (const [k, v] of Object.entries(sheet.resources)) {
      if (!v || (v.max === undefined && v.current === undefined)) continue
      if (hasPrimaryHp && k.toLowerCase() === 'hp') continue
      const cur = Number(v.current ?? 0)
      const max = Number(v.max ?? cur)
      rawEntries.push({ key: k, label: localizeResourceLabel(k, chipLabelMap.get(k.toLowerCase()) || k, t), current: cur, max })
      seen.add(k.toLowerCase())
    }
  }

  for (const chip of chips) {
    const lk = chip.key.toLowerCase()
    if (seen.has(lk) || (hasPrimaryHp && lk === 'hp')) continue
    rawEntries.push({ key: chip.key, label: localizeResourceLabel(chip.key, chip.label, t), current: Number(chip.current ?? 0), max: Number(chip.max ?? 0) })
    seen.add(lk)
  }

  return rawEntries.map((item, idx) => ({
    ...item,
    colorVar: RESOURCE_PALETTE[idx % RESOURCE_PALETTE.length]!,
    wide: rawEntries.length === 1 || (rawEntries.length % 2 === 1 && idx === rawEntries.length - 1),
  }))
}

export function buildDossierAttrs(
  player: PlayerSeat,
  game: GameDetail,
  t: (key: string) => string,
  options?: DossierAttrOptions,
): DossierAttr[] {
  const sheet = (player.character_sheet || {}) as Record<string, unknown>
  const rawAttrs = sheet.attributes
  if (!rawAttrs || typeof rawAttrs !== 'object') return []

  const ruleAttrsMeta = (options?.ruleAttrs && (!Array.isArray(options.ruleAttrs) || options.ruleAttrs.length > 0))
    ? options.ruleAttrs
    : ((game as Record<string, unknown>).rule_attrs as Record<string, unknown> | Array<Record<string, unknown>> | undefined)
  const preferEnglish = Boolean(options?.preferEnglish)
  const maxByKey = new Map<string, number>()
  if (Array.isArray(ruleAttrsMeta)) {
    for (const spec of ruleAttrsMeta) {
      if (spec && typeof spec === 'object' && typeof spec.key === 'string') {
        const mx = readNum(spec.max)
        if (mx !== null && mx > 0) maxByKey.set(spec.key, mx)
      }
    }
  }

  // Consume ONLY server-provided attribute modifiers; NEVER compute ruleset formulas client-side.
  const rsChar = sheet.ruleset_character as Record<string, unknown> | undefined
  const serverMods = (
    (sheet.attribute_modifiers && typeof sheet.attribute_modifiers === 'object' ? sheet.attribute_modifiers : null)
    || (sheet.modifiers && typeof sheet.modifiers === 'object' ? sheet.modifiers : null)
    || (rsChar?.attribute_modifiers && typeof rsChar.attribute_modifiers === 'object' ? rsChar.attribute_modifiers : null)
  ) as Record<string, unknown> | null

  const entries = Object.entries(rawAttrs as Record<string, unknown>)
    .map(([key, rawVal]) => ({ key, value: readNum(rawVal) }))
    .filter((item): item is { key: string; value: number } => item.value !== null)

  if (!entries.length) return []
  const topVal = Math.max(...entries.map(e => e.value))
  const fallbackScale = topVal > 20 ? 100 : 20

  return entries.map(({ key, value }) => {
    const scale = maxByKey.get(key) || fallbackScale
    const modRaw = serverMods ? readNum(serverMods[key]) : null
    const localizedLabel = localizeAttrKey(key, t, ruleAttrsMeta, options?.locale)
    const englishLabel = englishAttrKey(key, ruleAttrsMeta)
    return {
      key,
      label: preferEnglish ? englishLabel : localizedLabel,
      localizedLabel,
      englishLabel,
      value,
      ...(modRaw !== null ? { modifier: modRaw } : {}),
      percent: clampPercent(value, scale),
      prime: value === topVal && entries.length > 1,
    }
  })
}

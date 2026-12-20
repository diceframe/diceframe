import type { RuleSummary } from '@/api/types'

export function isMacPlatform(): boolean {
  if (typeof navigator === 'undefined') return false
  return /mac|iphone|ipad|ipod/i.test(navigator.platform || navigator.userAgent || '')
}

export function platformShortcut(key: string): string {
  return isMacPlatform() ? `⌘${key}` : `Ctrl ${key}`
}

export function resolveRuleTitle(
  rule: Partial<RuleSummary> & Record<string, unknown> | null | undefined,
  locale: string,
  fallbackId = '',
): string {
  if (!rule) return fallbackId
  const isEn = !locale.toLowerCase().startsWith('zh')
  const candidates = isEn
    ? [rule.rule_name_en, rule.display_name, rule.rule_name, rule.name, rule.rule_id]
    : [rule.rule_name, rule.display_name, rule.name, rule.rule_name_en, rule.rule_id]
  for (const c of candidates) {
    if (typeof c === 'string' && c.trim()) return c.trim()
  }
  return fallbackId
}

export function resolveRuleDescription(
  rule: Partial<RuleSummary> & Record<string, unknown> | null | undefined,
  locale: string,
): string {
  if (!rule) return ''
  const isEn = !locale.toLowerCase().startsWith('zh')
  const candidates = isEn
    ? [rule.description_en, rule.description]
    : [rule.description, rule.description_en]
  for (const c of candidates) {
    if (typeof c === 'string' && c.trim()) return c.trim()
  }
  return ''
}

export function resolveRuleTitleById(
  ruleId: string | undefined,
  rules: ReadonlyArray<RuleSummary>,
  locale: string,
  fallbackName?: string,
): string {
  if (fallbackName && fallbackName.trim() && fallbackName !== ruleId) return fallbackName
  if (!ruleId) return ''
  const found = rules.find(r => r.rule_id === ruleId)
  return found ? resolveRuleTitle(found as unknown as Record<string, unknown>, locale, ruleId) : ruleId
}

const ATTR_KEY_TO_I18N: Record<string, string> = {
  str: 'attrStr',
  dex: 'attrDex',
  con: 'attrCon',
  int: 'attrInt',
  wis: 'attrWis',
  cha: 'attrCha',
  pow: 'attrPow',
  app: 'attrApp',
  siz: 'attrSiz',
  edu: 'attrEdu',
  luck: 'attrLuck',
  san: 'attrSan',
  mov: 'attrMov',
  body: 'attrBody',
  mind: 'attrMind',
  spirit: 'attrSpirit',
}

const ATTR_KEY_TO_EN: Record<string, string> = {
  str: 'STR',
  dex: 'DEX',
  con: 'CON',
  int: 'INT',
  wis: 'WIS',
  cha: 'CHA',
  pow: 'POW',
  app: 'APP',
  siz: 'SIZ',
  edu: 'EDU',
  luck: 'LUCK',
  san: 'SAN',
  mov: 'MOV',
  body: 'BODY',
  mind: 'MIND',
  spirit: 'SPIRIT',
}

export function englishAttrKey(
  key: string,
  ruleAttrs?: Record<string, unknown> | Array<Record<string, unknown>>,
): string {
  // Prefer authoritative server rule English labels if provided
  if (Array.isArray(ruleAttrs)) {
    const match = ruleAttrs.find(a => String(a.key || a.id || '').toLowerCase() === key.toLowerCase())
    if (match && typeof match.name_en === 'string' && match.name_en.trim()) return match.name_en.trim()
  } else if (ruleAttrs && typeof ruleAttrs === 'object') {
    const entry = ruleAttrs[key] ?? ruleAttrs[key.toUpperCase()] ?? ruleAttrs[key.toLowerCase()]
    if (entry && typeof entry === 'object' && typeof (entry as Record<string, unknown>).name_en === 'string') {
      const en = String((entry as Record<string, unknown>).name_en).trim()
      if (en) return en
    }
  }
  const known = ATTR_KEY_TO_EN[key.toLowerCase()]
  if (known) return known
  if (/^[a-zA-Z0-9_-]+$/.test(key)) return key.toUpperCase()
  return key
}

export function localizeAttrKey(
  key: string,
  t: (k: string) => string,
  ruleAttrs?: Record<string, unknown> | Array<Record<string, unknown>>,
): string {
  // Prefer authoritative server rule attribute labels if provided
  if (Array.isArray(ruleAttrs)) {
    const match = ruleAttrs.find(a => String(a.key || a.id || '').toLowerCase() === key.toLowerCase())
    if (match && typeof match.name === 'string' && match.name.trim()) return match.name
  } else if (ruleAttrs && typeof ruleAttrs === 'object') {
    const entry = ruleAttrs[key] ?? ruleAttrs[key.toUpperCase()] ?? ruleAttrs[key.toLowerCase()]
    if (typeof entry === 'string' && entry.trim()) return entry
    if (entry && typeof entry === 'object' && typeof (entry as Record<string, unknown>).name === 'string') {
      return String((entry as Record<string, unknown>).name)
    }
  }
  const i18nKey = ATTR_KEY_TO_I18N[key.toLowerCase()]
  if (i18nKey) {
    const translated = t(i18nKey)
    if (translated && translated !== i18nKey) return translated
  }
  return key
}

export function normalizeLoreType(raw?: string): string {
  const v = String(raw || 'world').trim().toLowerCase()
  if (v === 'npc' || v === 'character' || v === 'person') return 'npc'
  if (v === 'location' || v === 'place' || v === 'area') return 'location'
  if (v === 'faction' || v === 'org' || v === 'organization') return 'faction'
  if (v === 'item' || v === 'artifact' || v === 'equipment') return 'item'
  if (v === 'event' || v === 'history' || v === 'plot') return 'event'
  if (v === 'rule' || v === 'mechanic' || v === 'system') return 'rule'
  if (v === 'concept' || v === 'magic' || v === 'lore') return 'concept'
  if (v === 'world' || v === 'setting') return 'world'
  return 'custom'
}

const LORE_TYPE_I18N: Record<string, string> = {
  all: 'all',
  world: 'loreTypeWorld',
  npc: 'loreTypeNpc',
  location: 'loreTypeLocation',
  faction: 'loreTypeFaction',
  item: 'loreTypeItem',
  event: 'loreTypeEvent',
  rule: 'loreTypeRule',
  concept: 'loreTypeConcept',
  custom: 'loreTypeCustom',
}

export function loreTypeLabel(raw: string | undefined, t: (k: string) => string): string {
  if (raw === 'all') return t('all')
  const norm = normalizeLoreType(raw)
  const key = LORE_TYPE_I18N[norm] || 'loreTypeCustom'
  const val = t(key)
  return val && val !== key ? val : norm
}

export function stripNarrativeTags(text: string): string {
  if (!text) return ''
  return text
    .replace(/^\s*\[(SCENE|QUEST_ADD|QUEST_UPDATE|QUEST_DONE|ITEM_ADD|ITEM_REMOVE|STAT_CHANGE|HP_CHANGE|MP_CHANGE|SAN_CHANGE|BOND_UPDATE|RELATION_UPDATE|DECISION|FACT|LOCATION_ADD|TIME|WEATHER|MUSIC|SFX|CHECK|ROLL)[^\]]*\]\s*$/gim, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}

export function playUserStorageKey(gameKey: string): string {
  return `trpg_play_user_${gameKey}`
}

export function getSavedPlayUserId(gameKey: string): string {
  if (!gameKey) return ''
  try {
    return localStorage.getItem(playUserStorageKey(gameKey)) || ''
  } catch {
    return ''
  }
}

export function setSavedPlayUserId(gameKey: string, userId: string): void {
  if (!gameKey) return
  try {
    if (userId) localStorage.setItem(playUserStorageKey(gameKey), userId)
    else localStorage.removeItem(playUserStorageKey(gameKey))
  } catch { /* ignore */ }
}

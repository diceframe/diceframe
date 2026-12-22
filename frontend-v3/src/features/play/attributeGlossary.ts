type TranslateFn = (key: string, params?: Record<string, unknown>) => string

const ATTR_HELP_KEYS: Record<string, string> = {
  str: 'attrHelpStr',
  strength: 'attrHelpStr',
  dex: 'attrHelpDex',
  dexterity: 'attrHelpDex',
  agi: 'attrHelpDex',
  agility: 'attrHelpDex',
  con: 'attrHelpCon',
  constitution: 'attrHelpCon',
  vit: 'attrHelpCon',
  int: 'attrHelpInt',
  intelligence: 'attrHelpInt',
  wis: 'attrHelpWis',
  wisdom: 'attrHelpWis',
  per: 'attrHelpWis',
  perception: 'attrHelpWis',
  cha: 'attrHelpCha',
  charisma: 'attrHelpCha',
  app: 'attrHelpApp',
  appearance: 'attrHelpApp',
  pow: 'attrHelpPow',
  power: 'attrHelpPow',
  siz: 'attrHelpSiz',
  size: 'attrHelpSiz',
  edu: 'attrHelpEdu',
  education: 'attrHelpEdu',
  san: 'attrHelpSan',
  sanity: 'attrHelpSan',
  luck: 'attrHelpLuck',
  lck: 'attrHelpLuck',
  hp: 'attrHelpHp',
  ac: 'attrHelpAc',
  armor_class: 'attrHelpAc',
  defense: 'attrHelpAc',
  initiative: 'attrHelpInitiative',
  speed: 'attrHelpSpeed',
  gold: 'attrHelpGold',
}

function normalizeAttrKey(raw: string): string {
  return String(raw || '').trim().toLowerCase().replace(/[\s-]+/g, '_')
}

function stripLeadingLabel(text: string, labels: Array<unknown>): string {
  const body = text.trim()
  if (!body) return ''
  for (const rawLabel of labels) {
    const label = String(rawLabel || '').trim()
    if (!label) continue
    for (const colon of [':', '：']) {
      const prefix = `${label}${colon}`
      if (body.toLowerCase().startsWith(prefix.toLowerCase())) {
        const rest = body.slice(prefix.length).trim()
        if (rest) return rest
      }
    }
  }
  return body
}

/**
 * Resolve a plain-language explanation for an attribute or derived stat.
 * Rule attributes are authoritative: when the rule defines the attribute, its
 * description wins (and an omitted description stays empty rather than showing
 * a glossary meaning from another rule). The generic glossary only covers
 * derived stats (AC, HP, initiative, speed, currency) or missing legacy data.
 */
export function resolveAttributeHelp(
  rawKey: string,
  t: TranslateFn,
  ruleAttrs?: Array<Record<string, unknown>>,
): string {
  const norm = normalizeAttrKey(rawKey)
  if (!norm) return ''
  if (Array.isArray(ruleAttrs)) {
    const match = ruleAttrs.find((item) => {
      const id = normalizeAttrKey(String(item.key || item.id || item.name || ''))
      return id === norm
    })
    if (match) {
      const raw = String(match.description || match.desc || match.hint || '').trim()
      if (!raw) return ''
      return stripLeadingLabel(raw, [match.name, match.name_en, match.display_name])
    }
  }
  const i18nKey = ATTR_HELP_KEYS[norm]
  return i18nKey ? t(i18nKey) : ''
}

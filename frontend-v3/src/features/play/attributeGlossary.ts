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

/**
 * Resolve a beginner-friendly plain-language explanation for an attribute or derived stat.
 * Always prioritizes server-supplied rule attribute `description` before falling back to i18n glossary.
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
    const ruleDesc = String(match?.description || match?.desc || '').trim()
    if (ruleDesc) return ruleDesc
  }
  const i18nKey = ATTR_HELP_KEYS[norm]
  return i18nKey ? t(i18nKey) : ''
}

import type { CharacterPortrait } from '@/api/types'

export interface BuiltinPortrait {
  id: string
  ruleId: string
  index: number
  style: 'realistic' | 'anime'
  image: string
  position: string
}

const SUPPORTED_RULES = new Set([
  'dnd5e',
  'freeform_coc',
  'freeform_cyberpunk',
  'freeform_fantasy',
  'freeform_wuxia',
  'tavern_free',
])

const RULE_PORTRAIT_FILES = [
  'realistic-1.jpg',
  'realistic-2.jpg',
  'realistic-3.jpg',
  'realistic-4.jpg',
  'anime-1.jpg',
  'anime-2.jpg',
  'anime-3.jpg',
  'anime-4.jpg',
] as const

export function builtinRule(ruleId?: string): string {
  const normalized = String(ruleId || '').replace(/_en$/, '').toLowerCase()
  if (normalized.startsWith('dnd')) return 'dnd5e'
  if (normalized.includes('wuxia') || normalized.includes('xianxia')) return 'freeform_wuxia'
  if (normalized.includes('coc') || normalized.includes('cthulhu')) return 'freeform_coc'
  if (normalized.includes('cyber')) return 'freeform_cyberpunk'
  return SUPPORTED_RULES.has(normalized) ? normalized : 'freeform_fantasy'
}

function hash(value: string): number {
  let output = 2166136261
  for (let i = 0; i < value.length; i += 1) {
    output ^= value.charCodeAt(i)
    output = Math.imul(output, 16777619)
  }
  return output >>> 0
}

export function builtinPortraits(ruleId?: string): BuiltinPortrait[] {
  const rule = builtinRule(ruleId)
  return RULE_PORTRAIT_FILES.map((image, index) => ({
    id: `${rule}:${index}`,
    ruleId: rule,
    index,
    style: index < 4 ? 'realistic' : 'anime',
    image: `/v2-assets/avatars/v3/${rule}/${image}`,
    position: '50% 26%',
  }))
}

export function defaultBuiltinPortrait(ruleId?: string, seed?: string): BuiltinPortrait {
  const options = builtinPortraits(ruleId)
  return options[hash(`${builtinRule(ruleId)}|${seed || 'default'}`) % options.length]
}

export function resolveBuiltinPortrait(portrait?: CharacterPortrait | null, ruleId?: string, seed?: string): BuiltinPortrait {
  if (portrait?.kind === 'builtin' && portrait.id) {
    const [storedRule, rawIndex] = portrait.id.split(':')
    const options = builtinPortraits(storedRule)
    const index = Number(rawIndex)
    if (Number.isInteger(index) && index >= 0 && index < options.length) return options[index]
  }
  return defaultBuiltinPortrait(ruleId, seed)
}

export function initials(name?: string): string {
  const value = String(name || '?').trim()
  const chars = Array.from(value)
  if (!chars.length) return '?'
  if (/[\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]/.test(chars[0])) {
    return chars[0].toUpperCase()
  }
  return chars.slice(0, 2).join('').toUpperCase() || '?'
}

const MONOGRAM_HUES = [22, 38, 152, 186, 212, 256, 304, 344] as const

export function monogramHue(seed?: string): number {
  return MONOGRAM_HUES[hash(String(seed || 'npc').trim().toLowerCase()) % MONOGRAM_HUES.length]!
}

export function monogramSurfaceStyle(seed?: string): { background: string; borderColor: string; color: string } {
  const h = monogramHue(seed)
  return {
    background: `radial-gradient(circle at 32% 28%, hsl(${h} 38% 34%), hsl(${h} 30% 18%))`,
    borderColor: `hsl(${h} 48% 54% / 0.58)`,
    color: `hsl(${h} 72% 88%)`,
  }
}

export function hostileSurfaceStyle(): { background: string; borderColor: string; color: string } {
  return {
    background: 'radial-gradient(circle at 35% 30%, hsl(4 52% 38%), hsl(4 46% 24%))',
    borderColor: 'hsl(0 84% 68% / 0.8)',
    color: 'hsl(0 0% 98%)',
  }
}

export type SilhouetteGender = 'male' | 'female' | 'neutral'

export function silhouettePortraitUrl(gender: SilhouetteGender): string {
  return `/v2-assets/avatars/v3/default/${gender}.webp`
}

const FEMALE_HINT_RE = /小姐|女士|姑娘|夫人|太太|奶奶|婆婆|阿姨|大娘|大婶|少女|圣女|女巫|女仆|修女|姐姐|妹妹|公主|女王|王后|老板娘|师姐|师妹|女侠|女爵|莉莉|玛丽|艾莉|苏菲|克莱尔|伊丽莎白|夏洛特|安娜|\b(?:ms|mrs|miss|lady|queen|princess|duchess|sister|maid|witch|madam|madame|alice|anna|claire|elena|emily|lily|mary|sophie|victoria)\b/i
const MALE_HINT_RE = /^老[\u4e00-\u9fff]{1,3}$|先生|大叔|大爷|老爷|老爹|爷爷|老头|老汉|大汉|汉子|小伙|小哥|少年|壮汉|骑士|船长|局长|警长|神父|国王|王子|公爵|执事|管家|老板|掌柜|师兄|师弟|大侠|少侠|爵士|博士|教授|\b(?:mr|sir|lord|king|prince|duke|father|captain|butler|sheriff|detective|arthur|edward|henry|jack|james|john|thomas|william)\b/i

function escapeRegExp(raw: string): string {
  return raw.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function inferGenderFromContext(name: string, contextText?: string): SilhouetteGender | null {
  const ctx = String(contextText || '')
  if (!name || !ctx) return null
  const escaped = escapeRegExp(name)
  const idx = ctx.indexOf(name)
  if (idx < 0) return null
  // Inspect local snippet right after the name mention (e.g. "老佩里？他这人古怪得很")
  const windowAfter = ctx.slice(idx + name.length, idx + name.length + 36)
  const hasFemaleZh = /她/.test(windowAfter)
  const hasMaleZh = /他/.test(windowAfter)
  if (hasFemaleZh && !hasMaleZh) return 'female'
  if (hasMaleZh && !hasFemaleZh) return 'male'
  const nearEn = new RegExp(`${escaped}[^.!?\\n]{0,40}\\b(she|her|hers|he|him|his)\\b`, 'i').exec(ctx)
  if (nearEn) {
    return /^s?he$|^her/i.test(nearEn[1]) && nearEn[1].toLowerCase().startsWith('s') || nearEn[1].toLowerCase().startsWith('her')
      ? 'female'
      : 'male'
  }
  return null
}

/**
 * Determine whether an unassigned NPC avatar should render a male, female, or neutral
 * hooded silhouette: checks explicit metadata gender first, then honorific/name hints,
 * then nearby narration pronouns, and falls back to 'neutral' when truly unspecified.
 */
export function inferSilhouetteGender(
  name?: string,
  explicitGender?: string,
  contextText?: string,
): SilhouetteGender {
  const rawGender = String(explicitGender || '').trim().toLowerCase()
  if (rawGender) {
    if (/^(f|female|woman|girl|女|女性)$/.test(rawGender) || rawGender.includes('女') || rawGender.includes('female')) return 'female'
    if (/^(m|male|man|boy|男|男性)$/.test(rawGender) || rawGender.includes('男') || rawGender.includes('male')) return 'male'
  }
  const text = String(name || '').trim()
  if (text) {
    if (FEMALE_HINT_RE.test(text)) return 'female'
    if (MALE_HINT_RE.test(text)) return 'male'
    const byContext = inferGenderFromContext(text, contextText)
    if (byContext) return byContext
  }
  return 'neutral'
}

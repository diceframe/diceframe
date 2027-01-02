import { api } from '@/api/client'
import { createWorkbenchApi, type WorkbenchApi } from './workbench/api'
import type { WorkbenchDraft } from './workbench/draft'
import { createCharacterWorkbench } from './workbench/workbench'

export interface RuleQuickPreset {
  id: string
  name: string
  summary?: string
  draft: Record<string, unknown>
}

export interface GenericBuilderChoices {
  attributes: Array<{ key: string; name: string; options: number[] }>
  attribute_total?: number
  classes?: Array<string | { name?: string; id?: string }>
  class_levels_total?: number
}

export interface RuleBuilderDiscovery {
  supported: boolean
  quickPresets: RuleQuickPreset[]
  genericChoices: GenericBuilderChoices | null
}

export function withBuilderContextId(
  draft: Record<string, unknown>,
  contextId?: string,
): Record<string, unknown> {
  const trimmed = String(contextId || '').trim()
  if (!trimmed) return { ...draft }
  return { ...draft, context_id: trimmed }
}

const discoveryCache = new Map<string, RuleBuilderDiscovery>()

export async function discoverRuleBuilder(ruleId: string, language = '', contextId = ''): Promise<RuleBuilderDiscovery> {
  const cleanContextId = String(contextId || '').trim()
  const key = `${ruleId}::${language}::${cleanContextId}`
  const cached = discoveryCache.get(key)
  if (cached) return cached
  if (!ruleId) return { supported: false, quickPresets: [], genericChoices: null }
  try {
    const qs = language ? `?language=${encodeURIComponent(language)}` : ''
    const res = await api<{ ok?: boolean; choices?: Record<string, unknown> }>(
      `/rules/${encodeURIComponent(ruleId)}/builder/choices${qs}`,
      { method: 'POST', body: JSON.stringify(withBuilderContextId({}, cleanContextId)) },
    )
    const ch = (res?.choices && typeof res.choices === 'object' ? res.choices : null) as Record<string, unknown> | null
    if (!res?.ok || !ch) {
      const empty: RuleBuilderDiscovery = { supported: false, quickPresets: [], genericChoices: null }
      discoveryCache.set(key, empty)
      return empty
    }
    const rawPresets = Array.isArray(ch.quick_presets) ? ch.quick_presets : []
    const quickPresets: RuleQuickPreset[] = rawPresets
      .filter((p): p is Record<string, unknown> => Boolean(p && typeof p === 'object' && (p as Record<string, unknown>).draft))
      .map(p => ({
        id: String(p.id || p.ref || ''),
        name: String(p.name || p.id || ''),
        summary: String(p.summary || ''),
        draft: (p.draft && typeof p.draft === 'object' ? p.draft : {}) as Record<string, unknown>,
      }))
    const genericChoices: GenericBuilderChoices | null = Array.isArray(ch.attributes)
      ? {
          attributes: ch.attributes as GenericBuilderChoices['attributes'],
          attribute_total: Number(ch.attribute_total || 0),
          classes: Array.isArray(ch.classes) ? (ch.classes as GenericBuilderChoices['classes']) : [],
          class_levels_total: Number(ch.class_levels_total || 1),
        }
      : null
    const result: RuleBuilderDiscovery = {
      supported: quickPresets.length > 0 || genericChoices !== null,
      quickPresets,
      genericChoices,
    }
    discoveryCache.set(key, result)
    return result
  } catch {
    return { supported: false, quickPresets: [], genericChoices: null }
  }
}

function buildGenericDraft(generic: GenericBuilderChoices, name: string): Record<string, unknown> {
  const attrs: Record<string, number> = {}
  const ladders: Record<string, number[]> = {}
  for (const spec of generic.attributes) {
    const opts = [...(spec.options || [10])].sort((a, b) => a - b)
    ladders[spec.key] = opts
    attrs[spec.key] = opts[0] ?? 0
  }
  const total = Number(generic.attribute_total || 0)
  if (total > 0) {
    let left = total - Object.values(attrs).reduce((s, v) => s + v, 0)
    for (let guard = 0; left > 0 && guard < 400; guard += 1) {
      const sorted = [...generic.attributes].sort((a, b) => attrs[a.key] - attrs[b.key])
      let stepped = false
      for (const spec of sorted) {
        const next = (ladders[spec.key] || []).find(v => v > attrs[spec.key])
        if (next === undefined || next - attrs[spec.key] > left) continue
        left -= next - attrs[spec.key]
        attrs[spec.key] = next
        stepped = true
        break
      }
      if (!stepped) break
    }
  }
  const firstClass = (generic.classes || [])[0]
  const clsName = typeof firstClass === 'string' ? firstClass : String(firstClass?.name || firstClass?.id || '')
  const classLevels: Record<string, number> = clsName ? { [clsName]: Number(generic.class_levels_total || 1) } : {}
  return {
    name,
    character_name: name,
    attributes: attrs,
    class_levels: classLevels,
    skills: [],
  }
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

/**
 * The authored background story lives in canonical `ruleset_character.profile.backstory`
 * for authoritative characters; only legacy/non-canonical cards keep it at top level.
 */
export function characterBackstoryOf(character: Record<string, unknown> | null | undefined): string {
  if (!isPlainRecord(character)) return ''
  const canonical = character.ruleset_character
  if (isPlainRecord(canonical)) {
    const profile = canonical.profile
    return isPlainRecord(profile) && typeof profile.backstory === 'string' ? profile.backstory : ''
  }
  return typeof character.background === 'string' ? character.background : ''
}

/** Merge a non-empty authored story into canonical `profile.backstory`, preserving other profile fields. */
export function withCanonicalBackstory(
  character: Record<string, unknown>,
  backstory: string,
): Record<string, unknown> {
  const story = backstory.trim()
  if (!story) return { ...character }
  const canonical = character.ruleset_character
  if (!isPlainRecord(canonical)) {
    return { ...character, background: story }
  }
  const profile = isPlainRecord(canonical.profile) ? { ...canonical.profile } : {}
  profile.backstory = story
  return {
    ...character,
    ruleset_character: { ...canonical, profile },
  }
}

/** Replace (or clear) canonical `profile.backstory` without touching other profile fields. */
export function withRulesetBackstory(
  rulesetCharacter: Record<string, unknown> | null | undefined,
  backstory: string,
): Record<string, unknown> | null {
  if (!isPlainRecord(rulesetCharacter)) return null
  const profile = isPlainRecord(rulesetCharacter.profile) ? { ...rulesetCharacter.profile } : {}
  const story = backstory.trim()
  if (story) profile.backstory = story
  else delete profile.backstory
  const next: Record<string, unknown> = { ...rulesetCharacter }
  if (Object.keys(profile).length) next.profile = profile
  else delete next.profile
  return next
}

function workbenchLocale(language: string | undefined): 'zh-CN' | 'en' {
  return (language || '').trim().toLowerCase().startsWith('zh') ? 'zh-CN' : 'en'
}

/**
 * Authoritative (preset) characters are built by the workbench creation commit,
 * the same path the creation flow uses, instead of the legacy `/builder/finalize`.
 */
async function finalizePresetWithWorkbench(
  ruleId: string,
  draft: Record<string, unknown>,
  options: { language?: string; api?: WorkbenchApi },
): Promise<Record<string, unknown> | null> {
  const workbench = createCharacterWorkbench({
    ruleId,
    mode: 'creation',
    contentLocale: workbenchLocale(options.language),
    initialDraft: draft as WorkbenchDraft,
    api: options.api ?? createWorkbenchApi(ruleId),
    storage: null,
  })
  try {
    await workbench.refresh()
    if (workbench.evaluationStatus.value !== 'fresh' || workbench.readiness.value !== 'ready') return null
    const result = await workbench.commit()
    return result?.character ?? null
  } finally {
    workbench.dispose()
  }
}

export async function finalizeAuthoritativeCharacter(
  ruleId: string,
  discovery: RuleBuilderDiscovery,
  options: {
    presetId?: string
    name: string
    background?: string
    portrait?: unknown
    language?: string
    contextId?: string
    /** Test seam for the workbench creation path; production uses the default HTTP client. */
    api?: WorkbenchApi
  },
): Promise<Record<string, unknown> | null> {
  if (!discovery.supported) return null
  const cleanName = options.name.trim() || 'Adventurer'
  let draft: Record<string, unknown>
  let canonical: Record<string, unknown> | null = null
  if (discovery.quickPresets.length) {
    const preset = discovery.quickPresets.find(p => p.id === options.presetId) || discovery.quickPresets[0]
    draft = {
      ...preset.draft,
      name: cleanName,
    }
    canonical = await finalizePresetWithWorkbench(ruleId, draft, {
      language: options.language,
      api: options.api,
    })
  } else if (discovery.genericChoices) {
    draft = withBuilderContextId(buildGenericDraft(discovery.genericChoices, cleanName), options.contextId)
    const qs = options.language ? `?language=${encodeURIComponent(options.language)}` : ''
    const res = await api<{ ok?: boolean; character?: Record<string, unknown>; error?: string }>(
      `/rules/${encodeURIComponent(ruleId)}/builder/finalize${qs}`,
      { method: 'POST', body: JSON.stringify(draft) },
    )
    if (res?.ok && res.character) canonical = res.character
  }
  if (!canonical) return null
  const base: Record<string, unknown> = {
    ...canonical,
    character_name: cleanName,
    ...(options.portrait ? { portrait: options.portrait } : {}),
  }
  return withCanonicalBackstory(base, options.background || '')
}

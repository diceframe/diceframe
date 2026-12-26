import { computed, nextTick, onScopeDispose, ref, watch, type Ref } from 'vue'
import { api } from '@/api/client'
import type { RuleSummary, WorldSummary } from '@/api/types'

export const NARRATIVE_RUNTIME_ID = 'core:adventure'
const GRAPH_V2_FORMAT = 'diceframe:adventure-graph-v2'

export interface AdventureRequiredRuntime {
  id: string
  minimum_version: number
}

export interface AdventureSummary {
  adventure_id: string
  id?: string
  name?: string
  title?: string
  summary?: string
  description?: string
  opening_prompt?: string
  content_locale?: string
  supported_locales?: string[]
  format?: string
  estimated_minutes?: number
  custom?: boolean
  source_kind?: string
  source_id?: string
  world_policy?: 'fixed' | 'recommended' | 'portable' | string
  recommended_world_id?: string
  compatibility?: 'compatible' | 'incompatible' | string
  incompatibility_reasons?: string[]
  required_runtime?: AdventureRequiredRuntime | null
  required_rule_id?: string
  required_rule_name?: string
  [key: string]: unknown
}

export interface AdventuresResponse {
  ok?: boolean
  adventures?: AdventureSummary[]
}

export interface AdventureSourceIdentity {
  source_kind: string
  source_id: string
}

export interface AdventureIdentity extends AdventureSourceIdentity {
  adventure_id: string
}

export interface AdventureLaunchTarget {
  adventure_id: string
  source_kind?: string
  source_id?: string
  module_id?: string
}

export type AdventureIssueKey =
  | ''
  | 'adventureSelectionRequired'
  | 'adventureLaunchUnavailable'
  | 'adventureWorldMissing'
  | 'adventureLaunchIncompatible'
  | 'adventureSourceAmbiguous'

/** Discovery advice only; the server remains the compatibility authority. */
export function adventureMatchesRule(item: AdventureSummary, rule: RuleSummary): boolean {
  if (item.required_rule_id && item.required_rule_id !== rule.rule_id) return false
  const required = item.required_runtime
  const runtime = rule.ruleset_runtime
  const formats = (runtime?.capabilities as Record<string, unknown> | undefined)?.adventure_formats
  const supportedFormats = Array.isArray(formats) ? formats.map(String) : []
  if (
    !required?.id
    || !runtime
    || !Number.isInteger(required.minimum_version)
    || required.minimum_version < 1
    || !item.format
    || !supportedFormats.includes(item.format)
  ) {
    return false
  }
  const runtimeVersion = Number((runtime as unknown as Record<string, unknown>).version ?? 1)
  return required.id === NARRATIVE_RUNTIME_ID
    ? item.format === GRAPH_V2_FORMAT && required.minimum_version <= 1
    : runtime.id === required.id && runtimeVersion >= required.minimum_version
}

export function adventureSourceIdentity(item: AdventureSummary): AdventureSourceIdentity {
  return {
    source_kind: item.source_kind || (item.custom ? 'user' : 'builtin'),
    source_id: item.source_id || '',
  }
}

export function adventureIdOf(item: Pick<AdventureSummary, 'adventure_id' | 'id'>): string {
  return String(item.adventure_id || item.id || '')
}

/** Stable composite identity: the same adventure_id under two sources differs. */
export function adventureKey(item: AdventureSummary): string {
  const source = adventureSourceIdentity(item)
  return JSON.stringify([source.source_kind, source.source_id, adventureIdOf(item)])
}

export function adventureIdentity(item: AdventureSummary): AdventureIdentity {
  return { ...adventureSourceIdentity(item), adventure_id: adventureIdOf(item) }
}

export function parseAdventureKey(key: string): AdventureIdentity | null {
  if (!key) return null
  try {
    const value: unknown = JSON.parse(key)
    if (!Array.isArray(value) || value.length !== 3) return null
    const adventure_id = String(value[2] ?? '')
    if (!adventure_id) return null
    return {
      source_kind: String(value[0] ?? ''),
      source_id: String(value[1] ?? ''),
      adventure_id,
    }
  } catch {
    return null
  }
}

/**
 * Resolve a launch target against one catalogue projection without guessing source.
 */
export function resolveLaunchTarget(list: AdventureSummary[], target: AdventureLaunchTarget): AdventureSummary[] {
  const id = String(target.adventure_id || '')
  if (!id) return []
  const matchesId = (item: AdventureSummary) => adventureIdOf(item) === id
  const kind = String(target.source_kind || '').trim()
  if (kind) {
    const sourceId = String(target.source_id || '').trim()
    return list.filter(item => {
      if (!matchesId(item)) return false
      const source = adventureSourceIdentity(item)
      return source.source_kind === kind && source.source_id === sourceId
    })
  }
  const moduleId = String(target.module_id || '').trim()
  if (moduleId) {
    return list.filter(
      item => matchesId(item)
        && adventureSourceIdentity(item).source_kind === 'plugin'
        && (item.source_id || '') === moduleId,
    )
  }
  return list.filter(item => matchesId(item) && adventureSourceIdentity(item).source_kind !== 'plugin')
}

export function launchTargetFromQuery(query: Record<string, unknown>): AdventureLaunchTarget | null {
  const read = (key: string) => (typeof query[key] === 'string' ? String(query[key]).trim() : '')
  const adventure_id = read('adventure_id')
  if (!adventure_id) return null
  const source_kind = read('source_kind')
  if (source_kind) return { adventure_id, source_kind, source_id: read('source_id') }
  return { adventure_id, module_id: read('module_id') }
}

export function useAdventureSelection(options: {
  rule: Ref<string>
  world: Ref<string>
  language: Ref<string>
  active: Ref<boolean>
  supported: Ref<boolean>
  worlds?: Ref<WorldSummary[]>
  request?: typeof api
  setRule?: (id: string) => void
}) {
  const request = options.request || api
  const catalogue = ref<AdventureSummary[]>([])
  const adventures = ref<AdventureSummary[]>([])
  const selectedKey = ref('')
  const moduleId = ref('')
  const loading = ref(false)
  const loadIssue = ref<AdventureIssueKey>('')
  let sequence = 0
  let discoverySequence = 0
  let launchSequence = 0
  let initializing = false

  const installedWorldIds = computed(() => new Set(
    (options.worlds?.value || []).map(world => String(world.world_id || world.id || '')),
  ))

  const selectedProjection = computed(() =>
    adventures.value.find(item => adventureKey(item) === selectedKey.value),
  )

  const selectedAdventure = computed(() =>
    selectedProjection.value || catalogue.value.find(item => adventureKey(item) === selectedKey.value),
  )

  const requiredWorldId = computed(() => (
    selectedProjection.value?.world_policy === 'fixed'
      ? (selectedProjection.value.recommended_world_id || '')
      : ''
  ))

  const requiredWorldMissing = computed(() => Boolean(
    requiredWorldId.value && options.worlds && !installedWorldIds.value.has(requiredWorldId.value),
  ))

  const issue = computed<AdventureIssueKey>(() => {
    if (!options.active.value) return ''
    if (loadIssue.value) return loadIssue.value
    if (!selectedKey.value) return 'adventureSelectionRequired'
    if (!selectedProjection.value) return loading.value ? '' : 'adventureLaunchUnavailable'
    if (requiredWorldMissing.value) return 'adventureWorldMissing'
    if (selectedProjection.value.compatibility === 'incompatible' || !options.supported.value) {
      return 'adventureLaunchIncompatible'
    }
    return ''
  })

  const ready = computed(() =>
    !loading.value
    && options.active.value
    && !issue.value
    && selectedProjection.value?.compatibility === 'compatible',
  )

  const bindingPayload = computed(() => {
    const item = selectedProjection.value
    if (!item || !options.active.value) {
      return { adventure_id: '', adventure_source_kind: '', adventure_source_id: '' }
    }
    const source = adventureSourceIdentity(item)
    return {
      adventure_id: adventureIdOf(item),
      adventure_source_kind: source.source_kind,
      adventure_source_id: source.source_id,
    }
  })

  async function reload() {
    if (initializing) return
    const current = ++sequence
    loadIssue.value = ''
    if (!options.active.value) {
      adventures.value = []
      loading.value = false
      return
    }
    loading.value = true
    try {
      const qs = new URLSearchParams({
        rule_id: options.rule.value || '',
        world_id: options.world.value || '',
        language: options.language.value || '',
      })
      const result = await request<AdventuresResponse>(`/adventures?${qs.toString()}`)
      if (current !== sequence) return
      if (result.ok === false) throw new Error('catalogue unavailable')
      adventures.value = result.adventures || []
    } catch {
      if (current !== sequence) return
      adventures.value = []
      loadIssue.value = 'adventureLaunchUnavailable'
    } finally {
      if (current === sequence) loading.value = false
    }
  }

  const lastDiscoveredLang = ref('')

  async function discover() {
    const current = ++discoverySequence
    const lang = options.language.value || ''
    try {
      const result = await request<AdventuresResponse>(
        `/adventures?language=${encodeURIComponent(lang)}`,
      )
      if (current === discoverySequence) {
        catalogue.value = result.ok === false ? [] : (result.adventures || [])
        if (result.ok !== false) lastDiscoveredLang.value = lang
      }
    } catch {
      if (current === discoverySequence) catalogue.value = []
    }
  }

  function clearSelection() {
    ++launchSequence
    ++sequence
    initializing = false
    loading.value = false
    selectedKey.value = ''
    loadIssue.value = ''
  }

  watch(options.language, () => { void discover() }, { immediate: true })
  watch([options.rule, options.world, options.language, options.active], () => {
    if (options.active.value && selectedKey.value) void reload()
  }, { immediate: true })

  function restoreSelection(key: string): void {
    if (!key) return
    const identity = parseAdventureKey(key)
    loadIssue.value = ''
    if (!identity) {
      selectedKey.value = ''
      return
    }
    if (identity.source_kind === 'plugin' && identity.source_id !== moduleId.value) {
      moduleId.value = identity.source_id
    }
    selectedKey.value = key
    if (options.active.value) void reload()
  }

  function selectAdventure(key: string, rules: RuleSummary[]): Promise<void> {
    const identity = parseAdventureKey(key)
    if (!identity) {
      selectedKey.value = ''
      loadIssue.value = ''
      return Promise.resolve()
    }
    return initializeLaunch(identity, rules)
  }

  async function initializeLaunch(
    target: AdventureLaunchTarget | null | undefined, rules: RuleSummary[],
    autoFill: (apply: () => void) => void = apply => apply(),
  ) {
    if (!target || !target.adventure_id) return
    const launch = ++launchSequence
    const language = options.language.value
    const isCurrent = () => launch === launchSequence && language === options.language.value
    initializing = true
    ++sequence
    loading.value = true
    loadIssue.value = ''
    const contextModule = String(target.source_kind || '').trim() === 'plugin'
      ? String(target.source_id || '').trim()
      : String(target.module_id || '').trim()
    if (contextModule !== moduleId.value) moduleId.value = contextModule
    try {
      let items = catalogue.value
      const cachedMatch = lastDiscoveredLang.value === (language || '') && items.length > 0
        ? resolveLaunchTarget(items, target)
        : []
      if (cachedMatch.length !== 1) {
        const catalog = await request<AdventuresResponse>(`/adventures?language=${encodeURIComponent(language)}`)
        if (!isCurrent()) return
        if (catalog.ok === false) throw new Error('catalogue unavailable')
        items = catalog.adventures || []
        catalogue.value = items
        lastDiscoveredLang.value = language || ''
      }
      const matches = resolveLaunchTarget(items, target)
      if (matches.length !== 1) {
        autoFill(() => { selectedKey.value = '' })
        loadIssue.value = matches.length ? 'adventureSourceAmbiguous' : 'adventureLaunchUnavailable'
        return
      }
      const item = matches[0]!
      const source = adventureSourceIdentity(item)
      moduleId.value = source.source_kind === 'plugin' ? source.source_id : ''
      autoFill(() => { selectedKey.value = adventureKey(item) })
      const compatibleRules = rules.filter(rule => adventureMatchesRule(item, rule))
      if (!compatibleRules.length) {
        loadIssue.value = 'adventureLaunchIncompatible'
        return
      }
      const worldId = item.recommended_world_id || ''
      const targetWorld = worldId
        ? options.worlds?.value.find(world => String(world.world_id || world.id || '') === worldId)
        : undefined
      const chosenRule = compatibleRules.find(rule => rule.rule_id === options.rule.value) || compatibleRules[0]!
      if (targetWorld) autoFill(() => { options.world.value = String(targetWorld.world_id || targetWorld.id) })
      await nextTick()
      if (!isCurrent()) return
      autoFill(() => {
        if (options.setRule) options.setRule(chosenRule.rule_id)
        else options.rule.value = chosenRule.rule_id
      })
      await nextTick()
      if (!isCurrent()) return
      initializing = false
      await reload()
    } catch {
      if (isCurrent()) loadIssue.value = 'adventureLaunchUnavailable'
    } finally {
      if (launch === launchSequence) {
        initializing = false
        loading.value = false
      }
    }
  }

  onScopeDispose(() => {
    ++sequence
    ++discoverySequence
    ++launchSequence
  })

  return {
    adventures,
    catalogue,
    moduleId,
    selectedKey,
    selectedProjection,
    selectedAdventure,
    requiredWorldId,
    requiredWorldMissing,
    ready,
    issue,
    loading,
    bindingPayload,
    discover,
    reload,
    clearSelection,
    initializeLaunch,
    selectAdventure,
    restoreSelection,
  }
}

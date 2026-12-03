import { computed, nextTick, onScopeDispose, ref, watch, type Ref } from 'vue'
import { api } from '@/api/client'
import type { AdventureSummary, AdventuresResponse, RuleSummary, WorldTemplateSummary } from '@/api/types'
import type { MessageKey } from '@/i18n'
import { adventureMatchesRule } from '@/features/adventures/compatibility'

/** Declared source of one adventure package; never guessed from `adventure_id`. */
export interface AdventureSourceIdentity {
  source_kind: string
  source_id: string
}

/** Full identity of one adventure package: source plus adventure id. */
export interface AdventureIdentity extends AdventureSourceIdentity {
  adventure_id: string
}

/**
 * Launch input. New call sites pass the exact source identity; the legacy deep
 * link contract (`module_id + adventure_id`) is still accepted and then only
 * resolves inside that module.
 */
export interface AdventureLaunchTarget {
  adventure_id: string
  source_kind?: string
  source_id?: string
  /** Legacy deep link: owning content package of a plugin adventure. */
  module_id?: string
}

export function adventureSourceIdentity(item: AdventureSummary): AdventureSourceIdentity {
  return {
    source_kind: item.source_kind || (item.custom ? 'user' : 'builtin'),
    source_id: item.source_id || '',
  }
}

/** Stable catalogue identity: the same adventure_id under two sources differs. */
export function adventureKey(item: AdventureSummary): string {
  const source = adventureSourceIdentity(item)
  return JSON.stringify([source.source_kind, source.source_id, item.adventure_id])
}

export function adventureIdentity(item: AdventureSummary): AdventureIdentity {
  return { ...adventureSourceIdentity(item), adventure_id: item.adventure_id }
}

/** Read a selection key (also persisted in drafts) back into an exact identity. */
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
 * Resolve a launch target against one catalogue projection.
 *
 * - exact identity (`source_kind`/`source_id`/`adventure_id`) matches that source only;
 * - the legacy `module_id + adventure_id` deep link resolves inside that module,
 *   so plugin source isolation is preserved;
 * - a source-less legacy link stays in non-plugin sources, because a plugin
 *   package is only reachable through the module that declares it.
 *
 * Zero or several matches are both a failure: the server allows the same
 * `adventure_id` in several sources (`source_conflicts`), so the caller must
 * never pick one silently.
 */
export function resolveLaunchTarget(list: AdventureSummary[], target: AdventureLaunchTarget): AdventureSummary[] {
  const id = String(target.adventure_id || '')
  if (!id) return []
  const matchesId = (item: AdventureSummary) => item.adventure_id === id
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
    return list.filter(item => matchesId(item)
      && adventureSourceIdentity(item).source_kind === 'plugin'
      && (item.source_id || '') === moduleId)
  }
  return list.filter(item => matchesId(item) && adventureSourceIdentity(item).source_kind !== 'plugin')
}

/** Read the launch identity from a route query without guessing a source. */
export function launchTargetFromQuery(query: Record<string, unknown>): AdventureLaunchTarget | null {
  const read = (key: string) => (typeof query[key] === 'string' ? String(query[key]).trim() : '')
  const adventure_id = read('adventure_id')
  if (!adventure_id) return null
  const source_kind = read('source_kind')
  if (source_kind) return { adventure_id, source_kind, source_id: read('source_id') }
  return { adventure_id, module_id: read('module_id') }
}

/** Owns catalogue selection and launch handoff; server remains the compatibility authority. */
export function useAdventureSelection(options: {
  rule: Ref<string>; world: Ref<string>; language: Ref<string>; mode: Ref<string>; supported: Ref<boolean>
  /** Installed world templates; required to tell "recommended world missing" from "ready". */
  worlds?: Ref<WorldTemplateSummary[]>
  request?: typeof api
  setRule?: (id: string) => void
}) {
  const request = options.request || api
  const catalogue = ref<AdventureSummary[]>([])
  const adventures = ref<AdventureSummary[]>([])
  const selectedKey = ref('')
  const moduleId = ref('')
  const playMode = ref<'free' | 'adventure' | 'gal'>('free')
  const loading = ref(false)
  const loadIssue = ref<MessageKey | ''>('')
  let sequence = 0
  let discoverySequence = 0
  let launchSequence = 0
  let initializing = false
  const installedWorldIds = computed(() => new Set(
    (options.worlds?.value || []).map(world => String(world.world_id || world.id || '')),
  ))
  const availableModuleAdventures = computed(() => catalogue.value.filter(item => moduleId.value
    ? item.source_kind === 'plugin' && item.source_id === moduleId.value
    : item.source_kind !== 'plugin'))
  // The contextual list is the only authority for launch/binding.  The
  // discovery catalogue is still useful for explaining a blocked deep link
  // (for example when its fixed world is not installed), so keep it as a
  // display fallback without letting it make an adventure launchable.
  const selectedProjection = computed(() => adventures.value.find(item => adventureKey(item) === selectedKey.value))
  const selectedAdventure = computed(() => selectedProjection.value || catalogue.value.find(item => adventureKey(item) === selectedKey.value))
  // A fixed-world package whose world is not installed stays selected and
  // visible; it is blocked with its own explainable state instead of being
  // silently replaced by another world or dropped from the selection.
  const requiredWorldId = computed(() => (
    selectedProjection.value?.world_policy === 'fixed' ? (selectedProjection.value.recommended_world_id || '') : ''
  ))
  const requiredWorldMissing = computed(() => Boolean(
    requiredWorldId.value && options.worlds && !installedWorldIds.value.has(requiredWorldId.value),
  ))
  const issue = computed<MessageKey | ''>(() => {
    if (playMode.value === 'free' || playMode.value === 'gal') return ''
    if (loadIssue.value) return loadIssue.value
    if (!selectedKey.value) return 'adventureSelectionRequired'
    if (!selectedProjection.value) return loading.value ? '' : 'adventureLaunchUnavailable'
    if (requiredWorldMissing.value) return 'adventureWorldMissing'
    if (selectedProjection.value.compatibility === 'incompatible' || !options.supported.value) return 'adventureLaunchIncompatible'
    return ''
  })
  const ready = computed(() => !loading.value && playMode.value === 'adventure' && !issue.value && selectedProjection.value?.compatibility === 'compatible')
  const bindingPayload = computed(() => {
    const item = selectedProjection.value
    return item && playMode.value === 'adventure' ? {
      adventure_id: item.adventure_id,
      adventure_source_kind: adventureSourceIdentity(item).source_kind,
      adventure_source_id: adventureSourceIdentity(item).source_id,
    } : { adventure_id: '', adventure_source_kind: '', adventure_source_id: '' }
  })

  async function reload() {
    if (initializing) return
    const current = ++sequence
    loadIssue.value = ''
    if (options.mode.value !== 'template') {
      adventures.value = []
      loading.value = false
      return
    }
    loading.value = true
    try {
      const result = await request<AdventuresResponse>(`/adventures?rule_id=${encodeURIComponent(options.rule.value)}&world_id=${encodeURIComponent(options.world.value)}&language=${encodeURIComponent(options.language.value)}`)
      if (current !== sequence) return
      if (!result.ok) throw new Error('catalogue unavailable')
      adventures.value = result.adventures || []
    } catch {
      if (current !== sequence) return
      adventures.value = []
      loadIssue.value = 'adventureLaunchUnavailable'
    } finally {
      if (current === sequence) loading.value = false
    }
  }

  async function discover() {
    const current = ++discoverySequence
    if (options.mode.value !== 'template') { catalogue.value = []; return }
    try {
      const result = await request<AdventuresResponse>(`/adventures?language=${encodeURIComponent(options.language.value)}`)
      if (current === discoverySequence) catalogue.value = result.ok ? result.adventures || [] : []
    } catch { if (current === discoverySequence) catalogue.value = [] }
  }

  function selectPlayMode(value: 'free' | 'adventure' | 'gal') {
    playMode.value = value
    if (value !== 'adventure') {
      ++launchSequence
      ++sequence
      initializing = false
      loading.value = false
      selectedKey.value = ''; loadIssue.value = ''
    }
  }
  // A selection carries its own source identity, so only a plugin selection from
  // another module is invalidated when the module context moves. Builtin/user
  // selections survive (they do not belong to a content package).
  watch(moduleId, () => {
    if (initializing || !selectedKey.value) return
    const selected = parseAdventureKey(selectedKey.value)
    if (!selected) { selectedKey.value = ''; return }
    if (selected.source_kind === 'plugin' && selected.source_id !== moduleId.value) selectedKey.value = ''
  })
  watch([options.language, options.mode], discover, { immediate: true })
  watch([options.rule, options.world, options.language, options.mode], () => {
    if (selectedKey.value) void reload()
  }, { immediate: true })

  /** Restore a persisted selection; the stored key already carries its source. */
  function restoreSelection(key: string): void {
    if (!key) return
    const identity = parseAdventureKey(key)
    loadIssue.value = ''
    if (!identity) { selectedKey.value = ''; return }
    if (identity.source_kind === 'plugin' && identity.source_id !== moduleId.value) {
      moduleId.value = identity.source_id
    }
    selectedKey.value = key
    // The binding payload must come from the contextual projection, so a restored
    // selection loads its own projection instead of trusting the draft (or the
    // discovery list) to still describe the same package.
    if (options.mode.value === 'template') void reload()
  }

  /** Selector path: the catalogue key already carries the exact source identity. */
  function selectAdventure(key: string, rules: RuleSummary[]): Promise<void> {
    const identity = parseAdventureKey(key)
    if (!identity) { selectedKey.value = ''; loadIssue.value = ''; return Promise.resolve() }
    return initializeLaunch(identity, rules)
  }

  async function initializeLaunch(target: AdventureLaunchTarget | null | undefined, rules: RuleSummary[]) {
    if (!target || !target.adventure_id) return
    const launch = ++launchSequence
    const language = options.language.value
    const isCurrent = () => launch === launchSequence && language === options.language.value
    initializing = true
    ++sequence
    loading.value = true
    loadIssue.value = ''
    playMode.value = 'adventure'
    // Keep the module context (module lorebooks) available even when the package
    // itself cannot be resolved; the selection below only binds a verified item.
    const contextModule = String(target.source_kind || '').trim() === 'plugin'
      ? String(target.source_id || '').trim()
      : String(target.module_id || '').trim()
    if (contextModule !== moduleId.value) moduleId.value = contextModule
    try {
      const catalog = await request<AdventuresResponse>(`/adventures?language=${encodeURIComponent(language)}`)
      if (!isCurrent()) return
      if (!catalog.ok) throw new Error('catalogue unavailable')
      const items = catalog.adventures || []
      catalogue.value = items
      const matches = resolveLaunchTarget(items, target)
      if (matches.length !== 1) {
        // Several matches means a legacy link whose id exists in more than one
        // source: fail closed with an explainable state, never guess.
        selectedKey.value = ''
        loadIssue.value = matches.length ? 'adventureSourceAmbiguous' : 'adventureLaunchUnavailable'
        return
      }
      const item = matches[0]!
      const source = adventureSourceIdentity(item)
      moduleId.value = source.source_kind === 'plugin' ? source.source_id : ''
      selectedKey.value = adventureKey(item)
      const compatibleRules = rules.filter(rule => adventureMatchesRule(item, rule))
      if (!compatibleRules.length) { loadIssue.value = 'adventureLaunchIncompatible'; return }
      const worldId = item.recommended_world_id || ''
      const targetWorld = worldId
        ? options.worlds?.value.find(world => String(world.world_id || world.id || '') === worldId)
        : undefined
      const chosenRule = compatibleRules.find(rule => rule.rule_id === options.rule.value) || compatibleRules[0]!
      // Apply the world first: CreateView's world-default rule watcher runs before
      // reload, while this explicit rule choice is restored after that flush.
      // A fixed-world package never substitutes another world: it stays selected
      // and reports `adventureWorldMissing` until its world is installed.
      if (targetWorld) options.world.value = String(targetWorld.world_id || targetWorld.id)
      await nextTick()
      if (!isCurrent()) return
      if (options.setRule) options.setRule(chosenRule.rule_id)
      else options.rule.value = chosenRule.rule_id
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
  onScopeDispose(() => { ++sequence; ++discoverySequence; ++launchSequence })
  return {
    adventures, catalogue, moduleId, playMode, selectedKey, availableModuleAdventures, selectedAdventure,
    ready, issue, loading, bindingPayload, initializeLaunch, selectAdventure, restoreSelection, selectPlayMode,
  }
}
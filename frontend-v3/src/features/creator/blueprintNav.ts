/**
 * Unified Blueprint Navigation, Project Overview, Readiness Checklist, and
 * Multi-Component Store Suite Analyzer for Creator Studio.
 */

export type StudioViewKind =
  | 'overview'
  | 'manuscript'
  | 'scenes'
  | 'lorebook'
  | 'entity'
  | 'rule'
  | 'assets'
  | 'toolkit'
  | 'locale'
  | 'manifest'
  | 'doc'
  | 'jsonform'
  | 'source'

export interface BlueprintNavItem {
  id: string
  label: string
  view: StudioViewKind
  path?: string
  badge?: string
}

export interface BlueprintNavGroup {
  id: string
  labelKey: string
  items: BlueprintNavItem[]
}

export type DetectedModuleKind =
  | 'manuscript'
  | 'adventure'
  | 'world'
  | 'lorebook'
  | 'rule'
  | 'entities'
  | 'assets'
  | 'toolkit'
  | 'gameplay'
  | 'theme'

export interface ReadinessCheckItem {
  id: string
  labelKey: string
  hintKey: string
  done: boolean
  targetView: StudioViewKind
  targetPath?: string
  aiPromptKey?: string
}

export interface SuitePackagePlan {
  mode: 'single_content_pack' | 'single_runtime_plugin' | 'composite_suite'
  primaryType: string
  hasStaticContent: boolean
  hasExecutableCode: boolean
  hasThemeOrVoice: boolean
  detectedModules: DetectedModuleKind[]
  companionPackages: Array<{
    suffix: string
    pluginType: string
    reasonKey: string
  }>
}

export interface ProjectBlueprintSummary {
  name: string
  id: string
  version: string
  description: string
  groups: BlueprintNavGroup[]
  stats: {
    chapters: number
    scenes: number
    npcs: number
    lorebooks: number
    rules: number
    assets: number
    tools: number
  }
  readiness: ReadinessCheckItem[]
  readinessDoneCount: number
  suite: SuitePackagePlan
}

const LOCALE_FILE_RE = /(^|\/)locales\/[^/]+\/[^/]+\.json$/i
const LOREBOOK_RE = /(^|\/)content\/lorebooks\/[^/]+\.json$/i
const RULE_RE = /(^|\/)content\/rules\/[^/]+\.json$/i
const WORLD_RE = /(^|\/)content\/worlds\/[^/]+\.json$/i
const ASSET_RE = /(^|\/)content\/assets\/[^/]+\.json$/i
const ENTITY_RE = /(^|\/)content\/(?!rules\/|lorebooks\/|worlds\/|assets\/)[^/]+\/[^/]+\.json$/i

function fileStem(path: string): string {
  const seg = path.split('/').pop() || path
  return seg.replace(/\.[^.]+$/, '')
}

function parseJsonSafe(raw: string | undefined): Record<string, unknown> {
  if (!raw) return {}
  try {
    const parsed = JSON.parse(raw) as unknown
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : {}
  } catch {
    return {}
  }
}

export function resolveViewForPath(path: string): StudioViewKind {
  const lower = path.toLowerCase()
  if (lower === 'plugin.json') return 'manifest'
  if (lower.startsWith('manuscript/') && lower.endsWith('.md')) return 'manuscript'
  if (lower.endsWith('adventure.json')) return 'scenes'
  if (LOREBOOK_RE.test(path)) return 'lorebook'
  if (RULE_RE.test(path)) return 'rule'
  if (ASSET_RE.test(path)) return 'assets'
  if (LOCALE_FILE_RE.test(path)) return 'locale'
  if (ENTITY_RE.test(path) || WORLD_RE.test(path)) return 'entity'
  if (lower.endsWith('.md') || lower.endsWith('.markdown')) return 'doc'
  if (lower.endsWith('.json')) return 'jsonform'
  return 'source'
}

export function buildProjectBlueprint(
  files: ReadonlyArray<{ path: string; content: string }>,
  opts: { validated?: boolean; playtested?: boolean } = {},
): ProjectBlueprintSummary {
  const fileMap = new Map(files.map(f => [f.path, f.content]))
  const paths = files.map(f => f.path).sort()
  const manifest = parseJsonSafe(fileMap.get('plugin.json'))

  const name = String(manifest.name || '').trim()
  const id = String(manifest.id || '').trim()
  const version = String(manifest.version || '0.1.0').trim()
  const description = String(manifest.description || '').trim()

  const manuscriptPaths = paths.filter(p => p.startsWith('manuscript/') && p.toLowerCase().endsWith('.md'))
  const adventureJsonPaths = paths.filter(p => p.toLowerCase().endsWith('adventure.json'))
  const worldPaths = paths.filter(p => WORLD_RE.test(p))
  const lorebookPaths = paths.filter(p => LOREBOOK_RE.test(p))
  const rulePaths = paths.filter(p => RULE_RE.test(p))
  const entityPaths = paths.filter(p => ENTITY_RE.test(p))
  const assetPaths = paths.filter(p => ASSET_RE.test(p))
  const localePaths = paths.filter(p => LOCALE_FILE_RE.test(p))
  const runtimePaths = paths.filter(p => p.startsWith('runtime/') || p.endsWith('.py') || p.endsWith('.ts') || p.endsWith('.js'))
  const docPaths = paths.filter(p => (p === 'README.md' || p.startsWith('docs/')) && p.toLowerCase().endsWith('.md'))

  let chapters = 0
  let scenes = 0
  let npcs = 0
  const npcIds = new Set<string>()

  for (const p of manuscriptPaths) {
    const text = fileMap.get(p) || ''
    for (const line of text.split('\n')) {
      const s = line.trim()
      if (s.startsWith('### ')) scenes += 1
      else if (s.startsWith('## ')) chapters += 1
      else if (s.startsWith('@npc ')) npcIds.add(s.slice(5).trim())
    }
  }

  for (const p of adventureJsonPaths) {
    const adv = parseJsonSafe(fileMap.get(p))
    if (Array.isArray(adv.chapters)) chapters += adv.chapters.length
    if (Array.isArray(adv.nodes)) {
      for (const node of adv.nodes as Array<Record<string, unknown>>) {
        const nt = String(node.type || 'scene')
        if (nt === 'npc') npcs += 1
        else scenes += 1
      }
    }
  }

  for (const p of entityPaths) {
    if (/(^|\/)content\/npcs\//i.test(p)) npcs += 1
  }
  npcs += npcIds.size

  let assets = 0
  for (const p of assetPaths) {
    const doc = parseJsonSafe(fileMap.get(p))
    if (Array.isArray(doc.items)) assets += doc.items.length
    else assets += 1
  }

  const caps = Array.isArray(manifest.capabilities) ? manifest.capabilities.map(String) : []
  const tools = caps.filter(c => c.startsWith('tool.')).length + (runtimePaths.length > 0 && caps.length === 0 ? 1 : 0)

  // Detect modules & suite composition
  const detectedModules: DetectedModuleKind[] = []
  if (manuscriptPaths.length) detectedModules.push('manuscript')
  if (adventureJsonPaths.length) detectedModules.push('adventure')
  if (worldPaths.length) detectedModules.push('world')
  if (lorebookPaths.length) detectedModules.push('lorebook')
  if (rulePaths.length) detectedModules.push('rule')
  if (entityPaths.length) detectedModules.push('entities')
  if (assetPaths.length) detectedModules.push('assets')
  if (runtimePaths.length || String(manifest.plugin_type || '') === 'tool') detectedModules.push('toolkit')
  if (String(manifest.kind || '') === 'gameplay' || docPaths.some(p => p.startsWith('docs/'))) detectedModules.push('gameplay')
  if (String(manifest.plugin_type || '') === 'theme') detectedModules.push('theme')

  const hasStaticContent = Boolean(
    manuscriptPaths.length || adventureJsonPaths.length || worldPaths.length || lorebookPaths.length || rulePaths.length || entityPaths.length || assetPaths.length,
  )
  const pluginType = String(manifest.plugin_type || 'content-pack')
  const hasExecutableCode = Boolean(
    runtimePaths.length || pluginType === 'tool' || pluginType === 'ruleset-runtime' || pluginType === 'provider' || pluginType === 'channel-adapter',
  )
  const hasThemeOrVoice = pluginType === 'theme' || pluginType === 'voice-pack'

  const companionPackages: SuitePackagePlan['companionPackages'] = []
  let suiteMode: SuitePackagePlan['mode'] = 'single_content_pack'
  if (hasStaticContent && hasExecutableCode) {
    suiteMode = 'composite_suite'
    companionPackages.push({
      suffix: '-runtime',
      pluginType: pluginType === 'ruleset-runtime' ? 'ruleset-runtime' : 'tool',
      reasonKey: 'creatorSuiteCompanionRuntimeReason',
    })
  } else if (hasExecutableCode && !hasStaticContent) {
    suiteMode = 'single_runtime_plugin'
  }

  // Semantic Blueprint Groups
  const groups: BlueprintNavGroup[] = [
    {
      id: 'overview',
      labelKey: 'creatorNavOverview',
      items: [{ id: 'view:overview', label: 'overview', view: 'overview' }],
    },
  ]

  const storyItems: BlueprintNavItem[] = [
    ...manuscriptPaths.map(p => ({ id: `file:${p}`, label: fileStem(p), view: 'manuscript' as const, path: p, badge: 'MD' })),
    ...adventureJsonPaths.map(p => ({ id: `file:${p}`, label: fileStem(p), view: 'scenes' as const, path: p, badge: String(scenes || '') })),
  ]
  if (storyItems.length) {
    groups.push({ id: 'story', labelKey: 'creatorNavStoryFlow', items: storyItems })
  }

  const worldItems: BlueprintNavItem[] = [
    ...worldPaths.map(p => ({ id: `file:${p}`, label: fileStem(p), view: 'entity' as const, path: p, badge: 'WORLD' })),
    ...lorebookPaths.map(p => ({ id: `file:${p}`, label: fileStem(p), view: 'lorebook' as const, path: p, badge: 'LORE' })),
  ]
  if (worldItems.length) {
    groups.push({ id: 'world', labelKey: 'creatorNavWorldLore', items: worldItems })
  }

  const entityItems: BlueprintNavItem[] = [
    ...entityPaths.map(p => {
      const segs = p.split('/')
      const folder = segs.length >= 2 ? segs[segs.length - 2]!.toUpperCase() : ''
      return { id: `file:${p}`, label: fileStem(p), view: 'entity' as const, path: p, badge: folder }
    }),
    { id: 'view:assets', label: 'assets', view: 'assets', path: assetPaths[0] || 'content/assets/gallery.json', badge: assets ? String(assets) : undefined },
  ]
  groups.push({ id: 'entities', labelKey: 'creatorNavEntitiesAssets', items: entityItems })

  if (rulePaths.length) {
    groups.push({
      id: 'rules',
      labelKey: 'creatorNavRules',
      items: rulePaths.map(p => ({ id: `file:${p}`, label: fileStem(p), view: 'rule' as const, path: p, badge: 'RULE' })),
    })
  }

  if (hasExecutableCode || fileMap.has('config.schema.json')) {
    const toolItems: BlueprintNavItem[] = [
      { id: 'view:toolkit', label: 'toolkit', view: 'toolkit', path: runtimePaths[0] || 'plugin.json' },
      ...runtimePaths.map(p => ({ id: `file:${p}`, label: p.replace(/^runtime\//, ''), view: 'source' as const, path: p, badge: 'CODE' })),
    ]
    groups.push({ id: 'runtime', labelKey: 'creatorNavToolsRuntime', items: toolItems })
  }

  const metaItems: BlueprintNavItem[] = [
    ...(fileMap.has('plugin.json') ? [{ id: 'file:plugin.json', label: 'plugin.json', view: 'manifest' as const, path: 'plugin.json' }] : []),
    ...docPaths.map(p => ({ id: `file:${p}`, label: fileStem(p), view: 'doc' as const, path: p })),
    ...localePaths.map(p => ({
      id: `file:${p}`,
      label: p.split('/').slice(-2).join('/').replace(/\.json$/i, ''),
      view: 'locale' as const,
      path: p,
    })),
  ]
  if (metaItems.length) {
    groups.push({ id: 'meta', labelKey: 'creatorNavProjectMeta', items: metaItems })
  }

  const firstStoryPath = adventureJsonPaths[0] || manuscriptPaths[0] || rulePaths[0] || runtimePaths[0] || 'plugin.json'
  const firstStoryView = resolveViewForPath(firstStoryPath)

  const readiness: ReadinessCheckItem[] = [
    {
      id: 'meta',
      labelKey: 'creatorCheckMetaLabel',
      hintKey: 'creatorCheckMetaHint',
      done: Boolean(name && id && description),
      targetView: 'manifest',
      targetPath: 'plugin.json',
      aiPromptKey: 'creatorCheckMetaAiPrompt',
    },
    {
      id: 'core',
      labelKey: 'creatorCheckCoreLabel',
      hintKey: 'creatorCheckCoreHint',
      done: Boolean(scenes >= 1 || chapters >= 1 || rulePaths.length >= 1 || tools >= 1 || docPaths.some(p => p.startsWith('docs/'))),
      targetView: firstStoryView,
      targetPath: firstStoryPath,
      aiPromptKey: 'creatorAiPromptAdvOutline',
    },
    {
      id: 'depth',
      labelKey: 'creatorCheckDepthLabel',
      hintKey: 'creatorCheckDepthHint',
      done: Boolean(npcs >= 1 || lorebookPaths.length >= 1 || entityPaths.length >= 1 || rulePaths.length >= 1 || tools >= 1),
      targetView: entityPaths[0] ? 'entity' : lorebookPaths[0] ? 'lorebook' : 'overview',
      targetPath: entityPaths[0] || lorebookPaths[0],
      aiPromptKey: 'creatorAiPromptAdvNpcs',
    },
    {
      id: 'validated',
      labelKey: 'creatorCheckValidatedLabel',
      hintKey: 'creatorCheckValidatedHint',
      done: Boolean(opts.validated),
      targetView: 'overview',
      aiPromptKey: 'creatorAiPromptValidateFix',
    },
    {
      id: 'playtested',
      labelKey: 'creatorCheckPlaytestedLabel',
      hintKey: 'creatorCheckPlaytestedHint',
      done: Boolean(opts.playtested),
      targetView: 'overview',
    },
  ]

  return {
    name,
    id,
    version,
    description,
    groups,
    stats: {
      chapters,
      scenes,
      npcs,
      lorebooks: lorebookPaths.length,
      rules: rulePaths.length,
      assets,
      tools,
    },
    readiness,
    readinessDoneCount: readiness.filter(r => r.done).length,
    suite: {
      mode: suiteMode,
      primaryType: pluginType,
      hasStaticContent,
      hasExecutableCode,
      hasThemeOrVoice,
      detectedModules,
      companionPackages,
    },
  }
}

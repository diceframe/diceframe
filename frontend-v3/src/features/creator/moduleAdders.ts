/**
 * Composable module adders for Creator Studio.
 * Lets any creator project seamlessly add chapters, adventures, lorebooks,
 * NPCs, items, spells, rule extensions, visual assets, or companion tools
 * while keeping plugin.json contributes/capabilities cleanly wired.
 */

import type { CharacterCard } from '@/api/types'
import { creatorSlug } from '@/pages/workspace/creatorTemplates'

export type AddableModuleKind =
  | 'chapter'
  | 'adventure'
  | 'lorebook'
  | 'npc'
  | 'item'
  | 'spell'
  | 'rule'
  | 'world'
  | 'tool'

export interface ModuleInjectionResult {
  files: Record<string, string>
  openPath: string
}

function parseManifest(raw: string | undefined): Record<string, unknown> {
  if (!raw) return { schema_version: 1, id: 'my-pack', name: 'My Pack', version: '0.1.0', plugin_type: 'content-pack', contributes: {} }
  try {
    const parsed = JSON.parse(raw) as unknown
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : {}
  } catch {
    return {}
  }
}

function ensureContributePattern(manifest: Record<string, unknown>, key: string, pattern: string): void {
  const contributes = (manifest.contributes && typeof manifest.contributes === 'object' && !Array.isArray(manifest.contributes))
    ? { ...(manifest.contributes as Record<string, unknown>) }
    : {}
  const existing = Array.isArray(contributes[key]) ? (contributes[key] as string[]).map(String) : []
  if (!existing.includes(pattern)) existing.push(pattern)
  contributes[key] = existing
  manifest.contributes = contributes
}

function ensureCapability(manifest: Record<string, unknown>, cap: string): void {
  const caps = Array.isArray(manifest.capabilities) ? manifest.capabilities.map(String) : []
  if (!caps.includes(cap)) caps.push(cap)
  manifest.capabilities = caps
}

function uniqueSlugPath(
  basePrefix: string,
  slug: string,
  ext: string,
  existingPaths: ReadonlySet<string>,
): { path: string; id: string } {
  let id = slug
  let path = `${basePrefix}/${id}${ext}`
  let counter = 2
  while (existingPaths.has(path)) {
    id = `${slug}-${counter}`
    path = `${basePrefix}/${id}${ext}`
    counter += 1
  }
  return { path, id }
}

function uniqueAdventureSlug(slug: string, existingPaths: ReadonlySet<string>): string {
  let advSlug = slug
  let counter = 2
  while (
    existingPaths.has(`adventures/${advSlug}/adventure.json`)
    || existingPaths.has(`adventures/${advSlug}/manifest.json`)
  ) {
    advSlug = `${slug}-${counter}`
    counter += 1
  }
  return advSlug
}

export function buildModuleInjection(
  kind: AddableModuleKind,
  title: string,
  existingFiles: ReadonlyArray<{ path: string; content: string }>,
  locale = 'zh-CN',
): ModuleInjectionResult {
  const existingSet = new Set(existingFiles.map(f => f.path))
  const manifestRaw = existingFiles.find(f => f.path === 'plugin.json')?.content
  const manifest = parseManifest(manifestRaw)
  const slug = creatorSlug(title || kind)
  const lang = locale.startsWith('zh') ? 'zh-CN' : 'en'
  const out: Record<string, string> = {}
  let openPath = 'plugin.json'

  if (kind === 'chapter') {
    const existingChapters = existingFiles.filter(f => f.path.startsWith('manuscript/') && f.path.endsWith('.md')).length
    const prefix = String(existingChapters + 1).padStart(2, '0')
    openPath = uniqueSlugPath('manuscript', `${prefix}-${slug}`, '.md', existingSet).path
    out[openPath] = [
      `# ${title || 'New Chapter'}`,
      '',
      '## Act 1',
      '',
      '### Scene 1',
      '',
      '',
    ].join('\n')
  } else if (kind === 'adventure') {
    const advSlug = uniqueAdventureSlug(slug, existingSet)
    const root = `adventures/${advSlug}`
    const advPath = `${root}/adventure.json`
    openPath = advPath
    const advPackages = Array.isArray(manifest.adventure_packages) ? manifest.adventure_packages.map(String) : []
    if (!advPackages.includes(root)) advPackages.push(root)
    manifest.adventure_packages = advPackages
    out[`${root}/manifest.json`] = JSON.stringify({
      schema_version: 1,
      adventure_id: `plugin:${advSlug}`,
      version: String(manifest.version || '0.1.0'),
      format: 'diceframe:adventure-graph-v2',
      world_policy: 'portable',
      default_locale: lang,
      supported_locales: [lang],
    }, null, 2)
    out[advPath] = JSON.stringify({
      schema_version: 2,
      kind: 'adventure',
      id: advSlug,
      format: 'diceframe:adventure-graph-v2',
      source_ref: `creator:${advSlug}`,
      automation_level: 'guided',
      name: title || advSlug,
      summary: '',
      chapters: [],
      objectives: [],
      milestones: [],
      start_node_ids: ['start'],
      nodes: [
        { id: 'start', type: 'scene', name: title || 'Opening', description: '', transitions: [] },
      ],
    }, null, 2)
    out['plugin.json'] = `${JSON.stringify(manifest, null, 2)}\n`
  } else if (kind === 'lorebook') {
    const u = uniqueSlugPath('content/lorebooks', slug, '.json', existingSet)
    openPath = u.path
    ensureContributePattern(manifest, 'lorebooks', 'content/lorebooks/*.json')
    out[openPath] = JSON.stringify({
      schema_version: 3,
      id: u.id,
      name: title || u.id,
      description: '',
      entries: [
        { id: `${u.id}_1`, title: title || 'Entry 1', keywords: [u.id], content: '' },
      ],
    }, null, 2)
    out['plugin.json'] = `${JSON.stringify(manifest, null, 2)}\n`
  } else if (kind === 'world') {
    const u = uniqueSlugPath('content/worlds', slug, '.json', existingSet)
    openPath = u.path
    ensureContributePattern(manifest, 'worlds', 'content/worlds/*.json')
    out[openPath] = JSON.stringify({
      world_id: u.id,
      name: title || u.id,
      description: '',
      world_setting: '',
      opening_prompt: '',
      tags: [],
    }, null, 2)
    out['plugin.json'] = `${JSON.stringify(manifest, null, 2)}\n`
  } else if (kind === 'npc') {
    const u = uniqueSlugPath('content/npcs', slug, '.json', existingSet)
    openPath = u.path
    ensureContributePattern(manifest, 'npcs', 'content/npcs/*.json')
    out[openPath] = JSON.stringify({
      schema_version: 1,
      kind: 'npc',
      id: u.id,
      name: title || u.id,
      summary: '',
      personality: '',
      appearance: '',
      hooks: [],
    }, null, 2)
    out['plugin.json'] = `${JSON.stringify(manifest, null, 2)}\n`
  } else if (kind === 'item') {
    const u = uniqueSlugPath('content/items', slug, '.json', existingSet)
    openPath = u.path
    ensureContributePattern(manifest, 'items', 'content/items/*.json')
    out[openPath] = JSON.stringify({
      schema_version: 1,
      kind: 'item',
      id: u.id,
      name: title || u.id,
      rarity: 'common',
      summary: '',
      effects: '',
    }, null, 2)
    out['plugin.json'] = `${JSON.stringify(manifest, null, 2)}\n`
  } else if (kind === 'spell') {
    const u = uniqueSlugPath('content/spells', slug, '.json', existingSet)
    openPath = u.path
    ensureContributePattern(manifest, 'spells', 'content/spells/*.json')
    out[openPath] = JSON.stringify({
      schema_version: 1,
      kind: 'spell',
      id: u.id,
      name: title || u.id,
      level: 1,
      school: 'evocation',
      casting_time: '1 action',
      range: '60 ft',
      description: '',
    }, null, 2)
    out['plugin.json'] = `${JSON.stringify(manifest, null, 2)}\n`
  } else if (kind === 'rule') {
    const u = uniqueSlugPath('content/rules', slug, '.json', existingSet)
    openPath = u.path
    ensureContributePattern(manifest, 'rules', 'content/rules/*.json')
    ensureCapability(manifest, 'content.rule')
    out[openPath] = JSON.stringify({
      rule_id: u.id,
      rule_name: title || u.id,
      description: '',
      dice_system: 'd20',
      attribute_points: 27,
      hp_formula: '10 + CON',
      combat_model: 'hp_based',
      max_check_dc: 30,
      check_mechanic: {
        dice: 'd20',
        comparison: 'roll_plus_modifier_gte_target',
        critical: { success: 20, failure: 1 },
      },
      attributes: [
        { key: 'STR', name: 'STR', min: 1, max: 20 },
        { key: 'DEX', name: 'DEX', min: 1, max: 20 },
        { key: 'CON', name: 'CON', min: 1, max: 20 },
        { key: 'INT', name: 'INT', min: 1, max: 20 },
        { key: 'WIS', name: 'WIS', min: 1, max: 20 },
        { key: 'CHA', name: 'CHA', min: 1, max: 20 },
      ],
      skills: [
        { key: 'perception', name: 'Perception' },
        { key: 'persuasion', name: 'Persuasion' },
      ],
    }, null, 2)
    out['plugin.json'] = `${JSON.stringify(manifest, null, 2)}\n`
  } else if (kind === 'tool') {
    const u = uniqueSlugPath('runtime', slug, '.py', existingSet)
    openPath = u.path
    ensureCapability(manifest, `tool.${u.id.replace(/-/g, '_')}`)
    out[openPath] = [
      '"""Companion tool script for this DiceFrame Creator project."""',
      '',
      'def run(arguments: dict) -> dict:',
      '    return {"ok": True, "echo": arguments}',
      '',
    ].join('\n')
    if (!existingSet.has('config.schema.json')) {
      out['config.schema.json'] = `${JSON.stringify({ type: 'object', properties: {} }, null, 2)}\n`
    }
    out['plugin.json'] = `${JSON.stringify(manifest, null, 2)}\n`
  }

  return { files: out, openPath }
}

export function buildImportedLorebookInjection(
  bookId: string,
  exportedDoc: Record<string, unknown>,
  existingFiles: ReadonlyArray<{ path: string; content: string }>,
): ModuleInjectionResult {
  const existingSet = new Set(existingFiles.map(f => f.path))
  const manifest = parseManifest(existingFiles.find(f => f.path === 'plugin.json')?.content)
  ensureContributePattern(manifest, 'lorebooks', 'content/lorebooks/*.json')
  const slug = creatorSlug(bookId || String(exportedDoc.name || 'lorebook'))
  const u = uniqueSlugPath('content/lorebooks', slug, '.json', existingSet)
  const doc = { ...exportedDoc, id: u.id }
  return {
    openPath: u.path,
    files: {
      [u.path]: `${JSON.stringify(doc, null, 2)}\n`,
      'plugin.json': `${JSON.stringify(manifest, null, 2)}\n`,
    },
  }
}

export function buildImportedCharacterInjection(
  card: CharacterCard,
  existingFiles: ReadonlyArray<{ path: string; content: string }>,
): ModuleInjectionResult {
  const existingSet = new Set(existingFiles.map(f => f.path))
  const manifest = parseManifest(existingFiles.find(f => f.path === 'plugin.json')?.content)
  ensureContributePattern(manifest, 'character_templates', 'content/characters/*.json')
  const name = String(card.character_name || card.name || card.id || 'character')
  const slug = creatorSlug(name)
  const u = uniqueSlugPath('content/characters', slug, '.json', existingSet)
  return {
    openPath: u.path,
    files: {
      [u.path]: `${JSON.stringify({
        schema_version: 1,
        kind: 'character_template',
        id: u.id,
        name,
        race: card.race || '',
        class: card.class || '',
        level: card.level || 1,
        summary: card.background || '',
        attributes: card.attributes || {},
        skills: card.skills || [],
        portrait: card.portrait || undefined,
      }, null, 2)}\n`,
      'plugin.json': `${JSON.stringify(manifest, null, 2)}\n`,
    },
  }
}

function mergeVirtualFiles(
  base: ReadonlyArray<{ path: string; content: string }>,
  patch: Record<string, string>,
): Array<{ path: string; content: string }> {
  const map = new Map(base.map(f => [f.path, f.content]))
  for (const [path, content] of Object.entries(patch)) map.set(path, content)
  return Array.from(map.entries(), ([path, content]) => ({ path, content }))
}

export function buildBatchModuleInjection(
  items: ReadonlyArray<{ kind: AddableModuleKind; title: string }>,
  existingFiles: ReadonlyArray<{ path: string; content: string }>,
  locale = 'zh-CN',
): ModuleInjectionResult {
  let virtual = [...existingFiles]
  const files: Record<string, string> = {}
  let openPath = ''
  for (const item of items) {
    const inj = buildModuleInjection(item.kind, item.title, virtual, locale)
    Object.assign(files, inj.files)
    virtual = mergeVirtualFiles(virtual, inj.files)
    if (!openPath) openPath = inj.openPath
  }
  return { files, openPath }
}

export function buildBatchImportInjection(
  payload: {
    lorebooks?: ReadonlyArray<{ bookId: string; doc: Record<string, unknown> }>
    characters?: ReadonlyArray<CharacterCard>
  },
  existingFiles: ReadonlyArray<{ path: string; content: string }>,
): ModuleInjectionResult {
  let virtual = [...existingFiles]
  const files: Record<string, string> = {}
  let openPath = ''
  for (const lb of payload.lorebooks || []) {
    const inj = buildImportedLorebookInjection(lb.bookId, lb.doc, virtual)
    Object.assign(files, inj.files)
    virtual = mergeVirtualFiles(virtual, inj.files)
    if (!openPath) openPath = inj.openPath
  }
  for (const card of payload.characters || []) {
    const inj = buildImportedCharacterInjection(card, virtual)
    Object.assign(files, inj.files)
    virtual = mergeVirtualFiles(virtual, inj.files)
    if (!openPath) openPath = inj.openPath
  }
  return { files, openPath }
}

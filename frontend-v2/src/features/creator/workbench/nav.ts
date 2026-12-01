// Unified workbench navigation: one tree across manuscript, story entities,
// rule design, gameplay docs, toolkit runtime and project source files. The
// center work surface dispatches on the selected item's view kind.

export type NavView =
  | 'overview' | 'manuscript' | 'structure' | 'source' | 'doc' | 'jsonform'
  | 'entity' | 'scenes' | 'lorebook' | 'manifest' | 'rule' | 'mechanisms' | 'assets' | 'contract' | 'toolkit' | 'perms'

export interface NavItem {
  id: string
  label: string
  view: NavView
  path?: string
}

export interface NavGroup {
  id: string
  label: string
  items: NavItem[]
}

const PROJECT_FILES = ['plugin.json', 'config.schema.json', 'README.md', 'manifest.json']
const LOCALE_FILE_RE = /(^|\/)locales\/[^/]+\/[^/]+\.json$/

function isProjectFile(path: string): boolean {
  return PROJECT_FILES.includes(path)
}

const PROJECT_LABELS: Record<string, [string, string]> = {
  'plugin.json': ['工程信息', 'Project info'],
  'README.md': ['说明文档', 'Readme'],
  'config.schema.json': ['配置结构', 'Config schema'],
  'manifest.json': ['清单', 'Manifest'],
}

// Every project file gets a friendly surface: manifests/JSON open a form, prose
// opens a Markdown editor, and only genuinely code-like files stay as source.
function projectView(path: string): NavView {
  if (path === 'plugin.json') return 'manifest'
  if (path.toLowerCase().endsWith('.md')) return 'doc'
  if (path.toLowerCase().endsWith('.json')) return 'jsonform'
  return 'source'
}

function projectLabel(path: string, zh: boolean): string {
  const pair = PROJECT_LABELS[path]
  return pair ? (zh ? pair[0] : pair[1]) : path
}

function manuscriptFiles(files: Record<string, string>): string[] {
  return Object.keys(files)
    .filter(path => path.startsWith('manuscript/') && path.toLowerCase().endsWith('.md'))
    .sort()
}

function under(files: Record<string, string>, prefix: string, suffix?: string): string[] {
  return Object.keys(files)
    .filter(path => path.startsWith(prefix) && (!suffix || path.toLowerCase().endsWith(suffix)))
    .sort()
}

function stem(path: string): string {
  const name = path.split('/').pop() || path
  return name.replace(/\.[^.]+$/, '')
}

/** Build the left-rail groups for a project of the given kind. */
export function buildNav(files: Record<string, string>, kind: string, zh: boolean): NavGroup[] {
  const L = (cn: string, en: string) => (zh ? cn : en)
  const groups: NavGroup[] = []
  const projectGroup: NavGroup = {
    id: 'project', label: L('工程', 'Project'),
    items: Object.keys(files).filter(isProjectFile).sort()
      .map(path => ({ id: `src:${path}`, label: projectLabel(path, zh), view: projectView(path), path })),
  }

  if (kind === 'rule') {
    const ruleFiles = under(files, 'content/rules/', '.json')
    groups.push({
      id: 'design', label: L('规则设计', 'Rule design'),
      items: ruleFiles.map(path => ({ id: `rule:${path}`, label: stem(path), view: 'rule' as NavView, path })),
    })
    groups.push({
      id: 'source', label: L('源码', 'Source'),
      items: ruleFiles.map(path => ({ id: `src:${path}`, label: path.split('/').pop() || path, view: 'source' as NavView, path })),
    })
  } else if (kind === 'gameplay') {
    const docs = under(files, 'docs/', '.md')
    groups.push({
      id: 'design', label: L('设计', 'Design'),
      items: docs.map(path => ({ id: `doc:${path}`, label: stem(path), view: 'doc' as NavView, path })),
    })
    groups.push({ id: 'impl', label: L('实现', 'Implementation'), items: [{ id: 'contract', label: L('Provider 契约清单', 'Provider checklist'), view: 'contract' }] })
  } else if (kind === 'toolkit') {
    groups.push({ id: 'tools', label: L('工具', 'Tools'), items: [{ id: 'toolkit', label: L('工具卡片', 'Tool cards'), view: 'toolkit' }] })
    const runtime = under(files, 'runtime/')
    if (runtime.length) groups.push({ id: 'runtime', label: L('运行时', 'Runtime'), items: runtime.map(path => ({ id: `src:${path}`, label: path, view: 'source' as NavView, path })) })
    groups.push({ id: 'config', label: L('配置', 'Config'), items: [{ id: 'perms', label: L('权限与配置', 'Permissions'), view: 'perms' }] })
  } else {
    const ms = manuscriptFiles(files)
    if (ms.length) {
      groups.push({ id: 'manuscript', label: L('稿件', 'Manuscript'), items: ms.map(path => ({ id: `ms:${path}`, label: stem(path), view: 'manuscript' as NavView, path })) })
      groups.push({ id: 'story', label: L('故事', 'Story'), items: [{ id: 'structure', label: L('冒险结构', 'Adventure structure'), view: 'structure' }] })
    }
    // Structured entities get a form; other adventure JSON stays as source.
    // Any content/<type>/*.json (except rules, which have their own form),
    // at root or nested under adventures/<slug>/content, gets the entity form.
    const ENTITY_RE = /(^|\/)content\/(?!rules\/)[^/]+\/[^/]+\.json$/
    const entityItems = Object.keys(files)
      .filter(path => ENTITY_RE.test(path))
      .sort()
      .map(path => ({ id: `ent:${path}`, label: stem(path), view: 'entity' as NavView, path }))
    const storyItems = [...entityItems]
    // Ship-with-pack world books: content/lorebooks/*.json (lorebook-v3), root or nested.
    const LOREBOOK_RE = /(^|\/)content\/lorebooks\/[^/]+\.json$/
    const lorebookItems = Object.keys(files)
      .filter(path => LOREBOOK_RE.test(path))
      .sort()
      .map(path => ({ id: `lore:${path}`, label: stem(path), view: 'lorebook' as NavView, path }))
    if (lorebookItems.length) {
      groups.push({ id: 'lorebooks', label: L('世界书', 'World books'), items: lorebookItems })
    }
    // Other adventure JSON (pack manifest, events, …) gets a derived form instead
    // of raw source; locale overrides get their own group below.
    const manifestJson = (path: string) => path.split('/').pop()?.toLowerCase() === 'manifest.json'
    for (const path of under(files, 'adventures/').filter(path => path.toLowerCase().endsWith('.json') && !path.endsWith('adventure.json') && !ENTITY_RE.test(path) && !LOREBOOK_RE.test(path) && !LOCALE_FILE_RE.test(path)).sort()) {
      storyItems.push({
        id: `src:${path}`,
        label: manifestJson(path) ? L('打包清单', 'Pack manifest') : stem(path),
        view: 'jsonform' as NavView,
        path,
      })
    }
    // Without a manuscript, the adventure graph itself is the story source.
    if (!ms.length) {
      for (const path of Object.keys(files).filter(path => path.endsWith('adventure.json')).sort()) {
        storyItems.push({ id: `src:${path}`, label: L('场景编辑（adventure.json）', 'Scenes (adventure.json)'), view: 'scenes' as NavView, path })
      }
    }
    if (storyItems.length) {
      const story = groups.find(group => group.id === 'story')
      if (story) story.items.push(...storyItems)
      else groups.push({ id: 'story', label: L('故事', 'Story'), items: storyItems })
    }
  }

  // Locale overrides live next to the content they translate; a table beats raw JSON.
  const localeItems = Object.keys(files)
    .filter(path => LOCALE_FILE_RE.test(path))
    .sort()
    .map(path => ({
      id: `loc:${path}`,
      label: path.split('/').slice(-2).join('/').replace(/\.json$/i, ''),
      view: 'jsonform' as NavView,
      path,
    }))
  if (localeItems.length) groups.push({ id: 'locales', label: L('本地化', 'Locales'), items: localeItems })

  if (projectGroup.items.length) groups.push(projectGroup)
  // Markdown docs (e.g. gameplay design added in place) get an editable group
  // for kinds that don't already surface a design group.
  if (kind !== 'gameplay') {
    const docs = under(files, 'docs/', '.md')
    if (docs.length) {
      groups.splice(groups.length - (projectGroup.items.length ? 1 : 0), 0, {
        id: 'docs', label: L('文档', 'Docs'),
        items: docs.map(path => ({ id: `src:${path}`, label: stem(path), view: 'doc' as NavView, path })),
      })
    }
  }
  return groups
}

/** First meaningful selection when a project opens. */
export function defaultSelection(groups: NavGroup[]): NavItem | null {
  for (const group of groups) {
    if (group.items.length) return group.items[0]
  }
  return null
}
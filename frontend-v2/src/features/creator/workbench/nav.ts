// Unified workbench navigation: one tree across manuscript, story entities,
// rule design, gameplay docs, toolkit runtime and project source files. The
// center work surface dispatches on the selected item's view kind.

export type NavView =
  | 'overview' | 'manuscript' | 'structure' | 'source'
  | 'rule' | 'gameplay' | 'contract' | 'toolkit' | 'perms'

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

function isProjectFile(path: string): boolean {
  return PROJECT_FILES.includes(path)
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
      .map(path => ({ id: `src:${path}`, label: path, view: 'source' as NavView, path })),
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
      items: docs.map(path => ({ id: `doc:${path}`, label: stem(path), view: 'gameplay' as NavView, path })),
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
    const entities = [
      ...under(files, 'content/npcs/', '.json'),
      ...under(files, 'content/locations/', '.json'),
      ...under(files, 'content/encounters/', '.json'),
      ...under(files, 'adventures/').filter(path => path.endsWith('.json') && !path.endsWith('manifest.json') && !path.endsWith('adventure.json')),
    ]
    const storyItems = entities.map(path => ({ id: `src:${path}`, label: stem(path), view: 'source' as NavView, path }))
    if (storyItems.length) {
      const story = groups.find(group => group.id === 'story')
      if (story) story.items.push(...storyItems)
      else groups.push({ id: 'story', label: L('故事', 'Story'), items: storyItems })
    }
    if (!ms.length) {
      const adventureJson = Object.keys(files).filter(path => path.endsWith('adventure.json')).sort()
      if (adventureJson.length) groups.push({ id: 'story', label: L('故事', 'Story'), items: adventureJson.map(path => ({ id: `src:${path}`, label: path, view: 'source' as NavView, path })) })
    }
  }

  if (projectGroup.items.length) groups.push(projectGroup)
  return groups
}

/** First meaningful selection when a project opens. */
export function defaultSelection(groups: NavGroup[]): NavItem | null {
  for (const group of groups) {
    if (group.items.length) return group.items[0]
  }
  return null
}
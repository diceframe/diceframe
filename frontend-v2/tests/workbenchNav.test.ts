import { describe, expect, it } from 'vitest'
import { buildNav, defaultSelection } from '@/features/creator/workbench/nav'

describe('workbench nav', () => {
  it('adventure manuscript project groups manuscript, story and project', () => {
    const files = {
      'plugin.json': '{}',
      'manuscript/01-opening.md': '# T\n\n## 章\n\n### 场景\n',
      'content/npcs/guide.json': '{}',
    }
    const groups = buildNav(files, 'adventure', true)
    const ids = groups.map(group => group.id)
    expect(ids).toContain('manuscript')
    expect(ids).toContain('story')
    expect(ids).toContain('project')
    const story = groups.find(group => group.id === 'story')!
    expect(story.items.some(item => item.view === 'structure')).toBe(true)
    const npc = story.items.find(item => item.path === 'content/npcs/guide.json')!
    expect(npc.view).toBe('entity')
  })

  it('rule project exposes rule design and source', () => {
    const files = { 'plugin.json': '{}', 'content/rules/mistport.json': '{}' }
    const groups = buildNav(files, 'rule', true)
    const design = groups.find(group => group.id === 'design')!
    expect(design.items[0].view).toBe('rule')
    expect(groups.some(group => group.id === 'source')).toBe(true)
  })

  it('gameplay project exposes design docs and contract', () => {
    const files = { 'plugin.json': '{}', 'docs/gameplay-design.md': '# design' }
    const groups = buildNav(files, 'gameplay', true)
    expect(groups.some(group => group.items.some(item => item.view === 'gameplay'))).toBe(true)
    expect(groups.some(group => group.items.some(item => item.view === 'contract'))).toBe(true)
  })

  it('toolkit project exposes tools, runtime and permissions', () => {
    const files = { 'plugin.json': '{}', 'runtime/server.py': 'print(1)' }
    const groups = buildNav(files, 'toolkit', true)
    expect(groups.some(group => group.items.some(item => item.view === 'toolkit'))).toBe(true)
    expect(groups.some(group => group.items.some(item => item.view === 'perms'))).toBe(true)
    expect(groups.some(group => group.id === 'runtime')).toBe(true)
  })

  it('defaultSelection picks the first item', () => {
    const groups = buildNav({ 'plugin.json': '{}', 'manuscript/a.md': '# T' }, 'adventure', true)
    expect(defaultSelection(groups)?.view).toBe('manuscript')
  })

  it('nested adventure entities get the entity view, adventure.json stays source', () => {
    const files = {
      'plugin.json': '{}',
      'adventures/pack/adventure.json': '{}',
      'adventures/pack/content/npcs/guide.json': '{}',
    }
    const groups = buildNav(files, 'adventure', true)
    const story = groups.find(group => group.id === 'story')!
    expect(story.items.find(item => item.path === 'adventures/pack/content/npcs/guide.json')!.view).toBe('entity')
    expect(story.items.find(item => item.path === 'adventures/pack/adventure.json')!.view).toBe('scenes')
  })

  it('plugin.json opens the manifest form view', () => {
    const groups = buildNav({ 'plugin.json': '{}', 'README.md': '#r' }, 'adventure', true)
    const project = groups.find(group => group.id === 'project')!
    expect(project.items.find(item => item.path === 'plugin.json')!.view).toBe('manifest')
    expect(project.items.find(item => item.path === 'README.md')!.view).toBe('source')
  })

  it('any content/<type> entity gets the form: items and monsters too', () => {
    const files = {
      'plugin.json': '{}',
      'content/items/sword.json': '{}',
      'adventures/p/content/monsters/goblin.json': '{}',
      'adventures/p/content/rules/extra.json': '{}',
    }
    const story = buildNav(files, 'adventure', true).find(group => group.id === 'story')!
    expect(story.items.find(item => item.path === 'content/items/sword.json')!.view).toBe('entity')
    expect(story.items.find(item => item.path === 'adventures/p/content/monsters/goblin.json')!.view).toBe('entity')
    // rules files are not the generic entity view (they fall back to source here)
    expect(story.items.find(item => item.path === 'adventures/p/content/rules/extra.json')?.view).toBe('source')
  })

  it('pack world books (content/lorebooks/*.json) get the lorebook view', () => {
    const files = { 'plugin.json': '{}', 'content/lorebooks/main.json': '{}', 'adventures/p/content/lorebooks/extra.json': '{}' }
    const lore = buildNav(files, 'adventure', true).find(group => group.id === 'lorebooks')!
    expect(lore.items.map(item => item.view)).toEqual(['lorebook', 'lorebook'])
  })

  it('markdown docs appear as a readable group for non-gameplay kinds', () => {
    const groups = buildNav({ 'plugin.json': '{}', 'docs/gameplay-design.md': '# x' }, 'adventure', true)
    const docs = groups.find(group => group.id === 'docs')!
    expect(docs.items[0].path).toBe('docs/gameplay-design.md')
    expect(docs.items[0].view).toBe('gameplay')
  })
})
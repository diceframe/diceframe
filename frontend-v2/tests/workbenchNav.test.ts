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
    expect(story.items.some(item => item.path === 'content/npcs/guide.json')).toBe(true)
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
})
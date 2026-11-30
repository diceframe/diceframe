import { describe, expect, it } from 'vitest'
import { computeContentOverview, detectProjectKind } from '../src/features/creator/contentOverview'

const adventureJson = {
  chapters: [{ id: 'ch1' }, { id: 'ch2' }],
  nodes: [
    { id: 'start', type: 'scene' },
    { id: 'square', type: 'scene' },
    { id: 'well', type: 'scene' },
    { id: 'tunnel', type: 'scene' },
    { id: 'guardian', type: 'encounter' },
    { id: 'ending', type: 'scene' },
  ],
}

function adventureFiles(extra: Record<string, string> = {}): Record<string, string> {
  return {
    'plugin.json': JSON.stringify({ kind: 'adventure' }),
    'adventures/pack-1/adventure.json': JSON.stringify(adventureJson),
    ...extra,
  }
}

describe('creator content overview', () => {
  it('detects the adventure kind from plugin.json', () => {
    expect(detectProjectKind(adventureFiles())).toBe('adventure')
  })

  it('counts chapters, scenes including encounters, and node NPCs', () => {
    const overview = computeContentOverview(adventureFiles(), 'adventure', true)
    const stat = (label: string) => overview!.stats.find(s => s.label === label)!.value
    expect(stat('章节')).toBe(2)
    // encounter 也是场景：5 scene + 1 encounter = 6
    expect(stat('场景')).toBe(6)
    expect(stat('NPC')).toBe(0)
  })

  it('counts standalone content/npcs files as NPCs', () => {
    const files = adventureFiles({
      'content/npcs/mara.json': '{}',
      'adventures/pack-1/content/npcs/mayor.json': '{}',
      'adventures/pack-1/content/npcs/guardian.json': '{}',
      'content/items/lantern.json': '{}',
      'docs/npcs-notes.md': 'not a npc file',
    })
    const overview = computeContentOverview(files, 'adventure', true)
    const stat = (label: string) => overview!.stats.find(s => s.label === label)!.value
    // 工程根与冒险包内的 content/npcs/ 都计入
    expect(stat('NPC')).toBe(3)
    // 有 NPC 后不再提示「还没有 NPC」
    expect(overview!.hints).not.toContain('还没有 NPC，试试说"加两个 NPC"')
  })

  it('counts manuscript chapters, scenes and NPC markers', () => {
    // 稿件工程只存 Markdown：总览必须按解析器将生成的章节/场景计数，
    // 否则刚写完的章节在总览里仍然是 0。
    const files = {
      'plugin.json': JSON.stringify({ kind: 'adventure' }),
      'manuscript/01-opening.md': [
        '# 夜雾', '', '## 第一幕', '', '### 场景 1', '', '@npc mara', '@npc chen', '',
        '### 场景 2', '', '@npc mara', '', '## 第二幕', '', '### 场景 3', '',
      ].join('\n'),
    }
    const overview = computeContentOverview(files, 'adventure', true)!
    const stat = (label: string) => overview.stats.find(s => s.label === label)!.value
    expect(stat('章节')).toBe(2)
    expect(stat('场景')).toBe(3)
    expect(stat('NPC')).toBe(2)
    expect(overview.hints).not.toContain('还没有 NPC，试试说"加两个 NPC"')
  })

  it('keeps English labels when zh is false', () => {
    const overview = computeContentOverview(adventureFiles(), 'adventure', false)
    expect(overview!.stats.map(s => s.label)).toEqual(['Chapters', 'Scenes', 'NPCs'])
  })
})

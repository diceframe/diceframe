import { describe, expect, it } from 'vitest'
import { detectStudioProjectKind, extractCreatorFileChanges } from '../useCreatorCopilot'

describe('useCreatorCopilot helpers', () => {
  it('detects project kind from manuscript, manifest, and file extensions', () => {
    expect(detectStudioProjectKind([
      { path: 'plugin.json', content: '{}' },
      { path: 'manuscript/01-opening.md', content: '# Intro' },
    ])).toBe('manuscript')

    expect(detectStudioProjectKind([
      { path: 'plugin.json', content: JSON.stringify({ kind: 'rule', content_profile: 'ruleset' }) },
    ])).toBe('rule')

    expect(detectStudioProjectKind([
      { path: 'plugin.json', content: JSON.stringify({ plugin_type: 'tool' }) },
      { path: 'tool.py', content: 'print(1)' },
    ])).toBe('toolkit')

    expect(detectStudioProjectKind([
      { path: 'plugin.json', content: JSON.stringify({ kind: 'adventure' }) },
    ])).toBe('adventure')
  })

  it('extracts mutated file paths and revision from creator tool results', () => {
    expect(extractCreatorFileChanges({
      tool: 'creator_project_update',
      ok: true,
      result: { ok: true, changed: ['plugin.json', 'manuscript/01-opening.md'], revision: 4 },
    })).toEqual({
      tool: 'creator_project_update',
      paths: ['plugin.json', 'manuscript/01-opening.md'],
      revision: 4,
    })

    expect(extractCreatorFileChanges({
      tool: 'creator_manuscript_patch',
      ok: true,
      result: { ok: true, path: 'manuscript/02-clue.md', project: { revision: 5 } },
    })).toEqual({
      tool: 'creator_manuscript_patch',
      paths: ['manuscript/02-clue.md'],
      revision: 5,
    })

    expect(extractCreatorFileChanges({
      tool: 'creator_project_validate',
      ok: true,
      result: { ok: true },
    })).toBeNull()

    expect(extractCreatorFileChanges({
      tool: 'creator_project_update',
      ok: false,
      result: { ok: false },
    })).toBeNull()
  })
})

import { describe, expect, it } from 'vitest'
import {
  buildPatchOpsFromEntries,
  sectionFieldEntries,
  shortDigest,
  statusBadgeVariant,
  statusLabelKey,
} from '../workbenchFieldModel'

describe('workbenchFieldModel', () => {
  it('expands plain objects into depth-1 leaf rows and keeps protected top keys out of fallback', () => {
    const plan: Record<string, unknown> = {
      plan_version: 2,
      runtime: 'ext:demo',
      profile: 'tactical',
      module: { name: 'Alpha', version: '0.1.0' },
      flags: { smoke: true, retries: 3 },
      graph: { nodes: [{ id: 'n1' }] },
      tags: ['a', 'b'],
    }

    const fallback = sectionFieldEntries(plan, [])
    const paths = fallback.map(entry => entry.key)
    expect(paths).not.toContain('plan_version')
    expect(paths).not.toContain('runtime')
    expect(paths).not.toContain('profile')
    expect(paths).toEqual(expect.arrayContaining([
      'module.name', 'module.version', 'flags.smoke', 'flags.retries', 'graph.nodes', 'tags',
    ]))

    const explicit = sectionFieldEntries(plan, ['flags'])
    expect(explicit.map(entry => entry.path)).toEqual([['flags', 'smoke'], ['flags', 'retries']])
    expect(explicit.map(entry => entry.kind)).toEqual(['boolean', 'number'])
  })

  it('emits only changed set ops and validates JSON / number values locally', () => {
    const plan: Record<string, unknown> = {
      story: { title: 'Harbor', count: 2, published: false },
      rows: [1, 2],
    }
    const entries = sectionFieldEntries(plan, ['story', 'rows'])

    // Whitespace-only JSON formatting difference is not a semantic change.
    const rowsEntry = entries.find(entry => entry.key === 'rows')!
    rowsEntry.text = '[1, 2]'
    expect(buildPatchOpsFromEntries(entries).ops).toEqual([])

    entries.find(entry => entry.key === 'story.title')!.text = 'Harbor Aftermath'
    entries.find(entry => entry.key === 'story.published')!.checked = true
    rowsEntry.text = '[1, 2, 3]'
    const { ops, errors } = buildPatchOpsFromEntries(entries)
    expect(errors).toEqual({})
    expect(ops).toEqual([
      { op: 'set', path: ['story', 'title'], value: 'Harbor Aftermath' },
      { op: 'set', path: ['story', 'published'], value: true },
      { op: 'set', path: ['rows'], value: [1, 2, 3] },
    ])

    // Invalid JSON on one row blocks that row and records a localized key.
    rowsEntry.text = '{not-json'
    const invalidJson = buildPatchOpsFromEntries(entries)
    expect(invalidJson.errors).toEqual({ rows: 'importWorkbenchInvalidJson' })
    expect(invalidJson.ops.map(op => op.path.join('.'))).toEqual(['story.title', 'story.published'])

    rowsEntry.text = '[1, 2, 3]'
    entries.find(entry => entry.key === 'story.count')!.text = 'not-a-number'
    const invalidNumber = buildPatchOpsFromEntries(entries)
    expect(invalidNumber.errors).toEqual({ 'story.count': 'importWorkbenchInvalidNumber' })
    expect(invalidNumber.ops.map(op => op.path.join('.'))).toEqual(['story.title', 'story.published', 'rows'])
  })

  it('maps statuses and digests for display', () => {
    expect(statusBadgeVariant('ready')).toBe('success')
    expect(statusBadgeVariant('needs_fix')).toBe('warning')
    expect(statusBadgeVariant('reviewing')).toBe('info')
    expect(statusLabelKey('draft')).toBe('importWorkbenchStatusDraft')
    expect(shortDigest('sha256:' + 'a'.repeat(64))).toBe('a'.repeat(12))
  })
})

import { describe, expect, it } from 'vitest'
import {
  actorViewOptions,
  actorViewWarnings,
  batchDiffStatusKey,
  batchNodeOptions,
  batchSummaryKeys,
  evidenceOutOfOrder,
  selectBatchNodeIds,
  sourceBlockRows,
  sourceSectionRows,
} from '../sourceAuthoringModel'

function authoredPlan(): Record<string, unknown> {
  return {
    source_library: {
      sections: [{ section_id: 'ch1', title: 'Chapter One', order: 1, resolution: 'compile' }],
      blocks: [
        {
          block_id: 'opening', name: 'Opening', section_ref: 'source_section:ch1', order: 1,
          text: 'Original text.', provenance: { kind: 'authored', revision: 1 },
          see_also_refs: ['source_block:record'],
        },
        {
          block_id: 'record', name: 'Record', section_ref: 'source_section:ch1', order: 2,
          text: 'Extracted text.', provenance: { kind: 'extracted' },
          evidence: [
            { source_sha256: 'a'.repeat(64), page: 3, block_id: 'b2', char_start: 5, char_end: 20, quote_sha256: 'b'.repeat(64) },
            { source_sha256: 'a'.repeat(64), page: 2, block_id: 'b1', char_start: 1, char_end: 10, quote_sha256: 'b'.repeat(64) },
          ],
        },
      ],
    },
    adventure: {
      nodes: [
        { id: 'n00', chapter_id: 'ch1', source_refs: [{ ref: 'source_block:opening', role: 'narration' }] },
        { id: 'n01', chapter_id: 'ch1' },
        { id: 'n02', chapter_id: 'ch1' },
        { id: 'branch', chapter_id: 'ch2' },
      ],
      objectives: [{ id: 'o_shared', name: 'Shared', node_ids: ['n00', 'n01', 'n02'] }],
      milestones: [],
      npc_entities: [{
        npc_id: 'keeper', name: 'Keeper',
        source_refs: [
          { ref: 'source_block:opening', role: 'gm_guidance' },
          { ref: 'source_block:record', role: 'reference' },
        ],
        actor_view: { knowledge_refs: ['source_block:opening'], dialogue_refs: ['source_block:record'] },
      }],
    },
  }
}

describe('source authoring model', () => {
  it('derives authored/extracted block rows and detects evidence order', () => {
    const plan = authoredPlan()
    expect(sourceSectionRows(plan)).toHaveLength(1)
    const blocks = sourceBlockRows(plan)
    expect(blocks[0]).toMatchObject({ block_id: 'opening', provenance_kind: 'authored', revision: 1, see_also_refs: ['source_block:record'] })
    expect(blocks[0].evidence).toEqual([])
    expect(blocks[1].evidence).toHaveLength(2)
    expect(evidenceOutOfOrder(blocks[0].evidence)).toBe(false)
    expect(evidenceOutOfOrder(blocks[1].evidence)).toBe(true)
  })

  it('selects batch nodes from explicit objective/chapter metadata and exclusions only', () => {
    const plan = authoredPlan()
    expect(selectBatchNodeIds(plan, { objectiveId: 'o_shared' })).toEqual(['n00', 'n01', 'n02'])
    expect(selectBatchNodeIds(plan, { objectiveId: 'o_shared', excludedIds: ['n01'] })).toEqual(['n00', 'n02'])
    expect(selectBatchNodeIds(plan, { chapterId: 'ch1' })).toEqual(['n00', 'n01', 'n02'])
    const options = batchNodeOptions(plan, { ref: 'source_block:opening', role: 'narration' })
    expect(options.find(item => item.node_id === 'n00')?.has_entry).toBe(true)
    expect(options.find(item => item.node_id === 'n01')?.has_entry).toBe(false)
  })

  it('projects actor views and warns on gm_guidance in dialogue refs', () => {
    const option = actorViewOptions(authoredPlan())[0]
    expect(option.knowledge_refs).toEqual(['source_block:opening'])
    expect(actorViewWarnings(option)).toEqual([])
    const leaky = actorViewWarnings({ ...option, dialogue_refs: ['source_block:opening'] })
    expect(leaky).toContain('importWorkbenchActorLeakWarning')
    expect(actorViewWarnings({ ...option, knowledge_refs: [], dialogue_refs: [] }))
      .toContain('importWorkbenchActorNoDialogueWarning')
  })

  it('maps batch diff statuses and counts', () => {
    expect(batchDiffStatusKey('insert')).toBe('importWorkbenchBatchInsert')
    expect(batchDiffStatusKey('unchanged')).toBe('importWorkbenchBatchUnchanged')
    const summary = batchSummaryKeys({
      ok: true, has_changes: true, changed_node_count: 2,
      candidate_digest: 'd2', base_digest: 'd1', current_digest: 'd1', base_digest_matched: true,
      operation: 'upsert', entry: { ref: 'source_block:opening', role: 'narration' },
      target_node_ids: ['n00', 'n01'], reference: null, excluded_targets: [],
      affected_chapters: [], affected_scenes: [], issues: [],
      diff: [
        { node_id: 'n00', chapter_id: 'ch1', scene_ref: '', status: 'insert', before: [], after: [], entry: null, previous: null },
        { node_id: 'n01', chapter_id: 'ch1', scene_ref: '', status: 'update', before: [], after: [], entry: null, previous: null },
      ],
    })
    expect(summary).toEqual({ importWorkbenchBatchInsert: 1, importWorkbenchBatchUpdate: 1 })
  })
})

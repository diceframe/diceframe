import { isPlainRecord } from './workbenchFieldModel'
import type { WorkbenchBatchDiff, WorkbenchBatchPreview, WorkbenchSourceRefEntry } from './api'

export interface SourceSectionRow {
  index: number
  section_id: string
  title: string
  order: number
  resolution: string
}

export interface SourceEvidenceRow {
  index: number
  page: number
  char_start: number
  char_end: number
  source_sha256: string
  quote_sha256: string
}

export interface SourceBlockRow {
  index: number
  block_id: string
  name: string
  section_ref: string
  order: number
  text: string
  provenance_kind: string
  revision: number
  evidence: SourceEvidenceRow[]
  see_also_refs: string[]
}

export interface BatchNodeOption {
  node_id: string
  chapter_id: string
  scene_ref: string
  source_ref_count: number
  has_entry: boolean
}

export interface ActorViewOption {
  npc_id: string
  name: string
  source_refs: WorkbenchSourceRefEntry[]
  knowledge_refs: string[]
  dialogue_refs: string[]
}

function arrayOf(value: unknown): unknown[] {
  return Array.isArray(value) ? value : []
}

function recordOf(value: unknown): Record<string, unknown> {
  return isPlainRecord(value) ? value : {}
}

function textOf(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function numberOf(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

export function sourceSectionRows(plan: Record<string, unknown>): SourceSectionRow[] {
  const library = recordOf(plan.source_library)
  return arrayOf(library.sections).map((raw, index) => {
    const row = recordOf(raw)
    return {
      index,
      section_id: textOf(row.section_id),
      title: textOf(row.title),
      order: numberOf(row.order),
      resolution: textOf(row.resolution) || 'compile',
    }
  })
}

export function sourceBlockRows(plan: Record<string, unknown>): SourceBlockRow[] {
  const library = recordOf(plan.source_library)
  return arrayOf(library.blocks).map((raw, index) => {
    const row = recordOf(raw)
    const provenance = recordOf(row.provenance)
    const evidence = arrayOf(row.evidence).map((entry, eIndex) => {
      const item = recordOf(entry)
      return {
        index: eIndex,
        page: numberOf(item.page),
        char_start: numberOf(item.char_start),
        char_end: numberOf(item.char_end),
        source_sha256: textOf(item.source_sha256),
        quote_sha256: textOf(item.quote_sha256),
      }
    })
    return {
      index,
      block_id: textOf(row.block_id),
      name: textOf(row.name),
      section_ref: textOf(row.section_ref),
      order: numberOf(row.order),
      text: textOf(row.text),
      provenance_kind: textOf(provenance.kind),
      revision: numberOf(provenance.revision),
      evidence,
      see_also_refs: arrayOf(row.see_also_refs).filter((item): item is string => typeof item === 'string'),
    }
  })
}

export function evidenceOutOfOrder(evidence: SourceEvidenceRow[]): boolean {
  let previous: [number, number] | null = null
  for (const item of evidence) {
    const current: [number, number] = [item.page, item.char_start]
    if (previous !== null && (current[0] < previous[0] || (current[0] === previous[0] && current[1] < previous[1]))) {
      return true
    }
    previous = current
  }
  return false
}

export function batchNodeOptions(
  plan: Record<string, unknown>,
  entry: { ref: string; role: string } | null = null,
): BatchNodeOption[] {
  const adventure = recordOf(plan.adventure)
  return arrayOf(adventure.nodes).map((raw) => {
    const row = recordOf(raw)
    const refs = arrayOf(row.source_refs).map(item => recordOf(item))
    return {
      node_id: textOf(row.id),
      chapter_id: textOf(row.chapter_id),
      scene_ref: textOf(row.scene_ref),
      source_ref_count: refs.length,
      has_entry: Boolean(entry && refs.some(ref =>
        textOf(ref.ref) === entry.ref && textOf(ref.role) === entry.role,
      )),
    }
  }).filter(item => Boolean(item.node_id))
}

/** Select target IDs from explicit Plan metadata only; never infer from titles or text. */
export function selectBatchNodeIds(
  plan: Record<string, unknown>,
  filter: {
    chapterId?: string
    objectiveId?: string
    milestoneId?: string
    excludedIds?: string[]
    options?: BatchNodeOption[]
  } = {},
): string[] {
  const chapterId = filter.chapterId || ''
  const objectiveId = filter.objectiveId || ''
  const milestoneId = filter.milestoneId || ''
  const excludedIds = filter.excludedIds || []
  const options = filter.options || batchNodeOptions(plan)
  const adventure = recordOf(plan.adventure)
  let selected: string[]
  if (objectiveId || milestoneId) {
    const ids = new Set<string>()
    for (const raw of arrayOf(adventure.objectives)) {
      const row = recordOf(raw)
      if (objectiveId && textOf(row.id) !== objectiveId) continue
      for (const nodeId of arrayOf(row.node_ids)) {
        if (typeof nodeId === 'string') ids.add(nodeId)
      }
    }
    for (const raw of arrayOf(adventure.milestones)) {
      const row = recordOf(raw)
      if (milestoneId && textOf(row.id) !== milestoneId) continue
      for (const nodeId of arrayOf(row.node_ids)) {
        if (typeof nodeId === 'string') ids.add(nodeId)
      }
    }
    selected = Array.from(ids)
  } else if (chapterId) {
    selected = options.filter(option => option.chapter_id === chapterId).map(option => option.node_id)
  } else {
    selected = options.map(option => option.node_id)
  }
  const excluded = new Set(excludedIds)
  return selected.filter(nodeId => !excluded.has(nodeId))
}

export function actorViewOptions(plan: Record<string, unknown>): ActorViewOption[] {
  const adventure = recordOf(plan.adventure)
  return arrayOf(adventure.npc_entities).map((raw) => {
    const row = recordOf(raw)
    const view = recordOf(row.actor_view)
    return {
      npc_id: textOf(row.npc_id),
      name: textOf(row.name) || textOf(row.npc_id),
      source_refs: arrayOf(row.source_refs).map(item => {
        const ref = recordOf(item)
        return { ref: textOf(ref.ref), role: textOf(ref.role) }
      }),
      knowledge_refs: arrayOf(view.knowledge_refs).filter((item): item is string => typeof item === 'string'),
      dialogue_refs: arrayOf(view.dialogue_refs).filter((item): item is string => typeof item === 'string'),
    }
  }).filter(item => Boolean(item.npc_id))
}

/** Return stable i18n keys for structural leakage warnings; never auto-adds refs. */
export function actorViewWarnings(option: ActorViewOption): string[] {
  const warnings: string[] = []
  const gmRefs = new Set(option.source_refs.filter(item => item.role === 'gm_guidance').map(item => item.ref))
  if (option.dialogue_refs.some(ref => gmRefs.has(ref))) warnings.push('importWorkbenchActorLeakWarning')
  if (!option.knowledge_refs.length) warnings.push('importWorkbenchActorNoKnowledgeWarning')
  if (!option.dialogue_refs.length) warnings.push('importWorkbenchActorNoDialogueWarning')
  return warnings
}

export function batchDiffStatusKey(status: WorkbenchBatchDiff['status']): string {
  switch (status) {
    case 'insert': return 'importWorkbenchBatchInsert'
    case 'update': return 'importWorkbenchBatchUpdate'
    case 'delete': return 'importWorkbenchBatchDelete'
    default: return 'importWorkbenchBatchUnchanged'
  }
}

export function batchSummaryKeys(preview: WorkbenchBatchPreview | null): Record<string, number> {
  if (!preview) return {}
  const counts: Record<string, number> = {}
  for (const item of preview.diff) {
    const key = batchDiffStatusKey(item.status)
    counts[key] = (counts[key] || 0) + 1
  }
  return counts
}

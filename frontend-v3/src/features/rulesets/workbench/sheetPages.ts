import {
  WORKBENCH_PAGES,
  pageForDraftField,
  pageForRequirement,
  pageForSectionKind,
  type WorkbenchPage,
} from './uiState'
import type {
  CharacterPlan,
  CharacterSheetProjection,
  Evaluation,
  Issue,
  SheetDiff,
  SheetSection,
  WorkbenchTarget,
} from './types.gen'

export interface BookPage {
  page: WorkbenchPage
  sections: SheetSection[]
}

export interface DiffCounts {
  added: number
  changed: number
  removed: number
}

export interface BookmarkItem {
  page: WorkbenchPage
  labelKey: string
  filled: number
  total: number
  empty: boolean
  issueCount: number
  newCount: number
}

export interface BookmarkCountsOptions {
  diffCounts?: Partial<Record<WorkbenchPage, DiffCounts>> | null
  issueCounts?: Partial<Record<WorkbenchPage, number>> | null
  /** Pages already read for the current revision; their new badges stay hidden. */
  seenPages?: readonly WorkbenchPage[] | null
}

function trimmed(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

/** Stable character key for per-character read state (card id, or seat identity). */
export function seenCharacterIdOf(target: WorkbenchTarget | null | undefined): string | null {
  if (!target) return null
  if (target.kind === 'card') return trimmed(target.card_id) || null
  if (target.kind === 'seat') {
    const gameKey = trimmed(target.game_key)
    const userId = trimmed(target.user_id)
    return gameKey && userId ? `seat:${gameKey}:${userId}` : null
  }
  return null
}

/** Revision identity for "new" badges; changes after commit/level-up or projection update. */
export function seenRevisionKey(
  evaluation: Pick<Evaluation, 'projection_revision' | 'expected_revision'> | null | undefined,
): string {
  if (!evaluation) return ''
  return `${evaluation.projection_revision}:${evaluation.expected_revision ?? 'new'}`
}

function sectionsOf(projection: CharacterSheetProjection | null | undefined): SheetSection[] {
  return projection && Array.isArray(projection.sections) ? projection.sections : []
}

/** Group server sheet sections into the book pages that actually exist in the projection. */
export function buildBookPages(projection: CharacterSheetProjection | null | undefined): BookPage[] {
  const grouped = new Map<WorkbenchPage, SheetSection[]>()
  for (const section of sectionsOf(projection)) {
    if (!section || typeof section !== 'object') continue
    const page = pageForSectionKind(section.kind)
    if (!page) continue
    const bucket = grouped.get(page)
    if (bucket) bucket.push(section)
    else grouped.set(page, [section])
  }
  return WORKBENCH_PAGES.flatMap((page) => {
    const bucket = grouped.get(page)
    return bucket ? [{ page, sections: bucket }] : []
  })
}

/** Count sheet-diff entries per book page; unknown section ids are ignored. */
export function diffCountsByPage(
  projection: CharacterSheetProjection | null | undefined,
  diff: SheetDiff | null | undefined,
): Partial<Record<WorkbenchPage, DiffCounts>> {
  const pageBySection = new Map<string, WorkbenchPage>()
  for (const section of sectionsOf(projection)) {
    if (!section || typeof section.id !== 'string') continue
    const page = pageForSectionKind(section.kind)
    if (page) pageBySection.set(section.id, page)
  }
  const counts: Partial<Record<WorkbenchPage, DiffCounts>> = {}
  const entries = Array.isArray(diff?.entries) ? diff!.entries : []
  for (const entry of entries) {
    if (!entry) continue
    const change = entry.change
    if (change !== 'added' && change !== 'changed' && change !== 'removed') continue
    const page = pageBySection.get(entry.section_id)
    if (!page) continue
    const bucket = counts[page] ?? { added: 0, changed: 0, removed: 0 }
    bucket[change] += 1
    counts[page] = bucket
  }
  return counts
}

/** Count non-info issues per book page via requirement id, falling back to the draft field. */
export function issueCountsByPage(
  plan: CharacterPlan | null | undefined,
  issues: readonly Issue[] | null | undefined,
): Partial<Record<WorkbenchPage, number>> {
  const requirements = Array.isArray(plan?.requirements) ? plan!.requirements : []
  const byId = new Map(requirements.map((requirement) => [requirement.id, requirement]))
  const counts: Partial<Record<WorkbenchPage, number>> = {}
  for (const issue of issues ?? []) {
    if (!issue) continue
    const severity = issue.severity ?? 'error'
    if (severity === 'info') continue
    let page: WorkbenchPage | null = null
    const requirement = issue.requirement_id ? byId.get(issue.requirement_id) : undefined
    if (requirement) page = pageForRequirement(requirement)
    if (!page && issue.field) page = pageForDraftField(issue.field)
    if (!page) continue
    counts[page] = (counts[page] ?? 0) + 1
  }
  return counts
}

/** Bookmark strip model: only pages derived from the projection get an item. */
export function bookmarkItems(
  pages: readonly BookPage[],
  options: BookmarkCountsOptions = {},
): BookmarkItem[] {
  const seen = new Set(options.seenPages ?? [])
  return pages.map(({ page, sections }) => {
    let filled = 0
    let total = 0
    for (const section of sections) {
      const sectionFilled = Number.isFinite(section.counts?.filled) ? section.counts.filled : 0
      const sectionEmpty = Number.isFinite(section.counts?.empty) ? section.counts.empty : 0
      filled += sectionFilled
      total += sectionFilled + sectionEmpty
    }
    return {
      page,
      labelKey: `workbenchPages.${page}`,
      filled,
      total,
      empty: filled === 0,
      issueCount: options.issueCounts?.[page] ?? 0,
      newCount: seen.has(page) ? 0 : (options.diffCounts?.[page]?.added ?? 0),
    }
  })
}

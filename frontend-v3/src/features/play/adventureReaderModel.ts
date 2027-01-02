/** Pure projections for the GM adventure reader (R5a-2), rule-neutral. */

export interface ReaderSection {
  ref: string
  id: string
  title: string
  path: string[]
  parent_ref: string | null
  order: number
  block_count: number
}

export interface ReaderBlockMeta {
  ref: string
  id: string
  name: string
  section_ref: string
  section_path: string[]
  order: number
  chars: number
  provenance_kind?: string
  revision?: number
}

export interface ReaderCatalog {
  sections: ReaderSection[]
  blocks: ReaderBlockMeta[]
  adventure?: Record<string, unknown> | null
}

export interface ReaderImageEntry {
  ref: string
  name: string
  image_url: string
  scene: string
  kind: 'handout' | 'scene_art' | 'map'
}

export interface ReaderTreeItem {
  ref: string
  id: string
  title: string
  depth: number
  block_refs: string[]
}

export function readerTree(catalog: ReaderCatalog | null): ReaderTreeItem[] {
  if (!catalog || !Array.isArray(catalog.sections)) return []
  const blocksBySection = new Map<string, string[]>()
  for (const block of catalog.blocks || []) {
    const sectionId = String(block.section_ref || '').replace(/^source_section:/, '')
    const list = blocksBySection.get(sectionId) || []
    list.push(block.ref)
    blocksBySection.set(sectionId, list)
  }
  return catalog.sections.map((section) => ({
    ref: section.ref,
    id: section.id,
    title: section.title || section.id,
    depth: Math.max(0, (section.path || []).length - 1),
    block_refs: blocksBySection.get(section.id) || [],
  }))
}

export function readerBlockOrder(catalog: ReaderCatalog | null): string[] {
  return readerTree(catalog).flatMap(item => item.block_refs)
}

/** Only server-revealed handouts carry an image_url; never invent fallback URLs. */
export function readerImages(
  reveals: unknown,
  sceneRef = '',
): ReaderImageEntry[] {
  if (!Array.isArray(reveals)) return []
  const items: ReaderImageEntry[] = []
  for (const raw of reveals) {
    if (!raw || typeof raw !== 'object') continue
    const row = raw as Record<string, unknown>
    const url = row.image_url
    if (typeof url !== 'string' || !url.trim()) continue
    const ref = String(row.ref || '')
    if (!ref.startsWith('handout:')) continue
    items.push({
      ref,
      name: String(row.name || ref),
      image_url: url,
      scene: sceneRef,
      kind: 'handout',
    })
  }
  return items
}

export function provenanceLabelKey(kind?: string): string {
  switch (kind) {
    case 'authored': return 'adventureReaderProvenanceAuthored'
    case 'extracted': return 'adventureReaderProvenanceExtracted'
    case 'adapted': return 'adventureReaderProvenanceAdapted'
    default: return 'adventureReaderProvenanceUnknown'
  }
}

export function sharedSourceKey(status?: string): string {
  return status === 'pending-r1-6' ? 'adventureReaderSharedPending' : 'adventureReaderLocalOnly'
}

export function isRefInCatalog(catalog: ReaderCatalog | null, ref: string): boolean {
  if (!catalog || !ref) return false
  return (catalog.blocks || []).some(item => item.ref === ref)
    || (catalog.sections || []).some(item => item.ref === ref)
}

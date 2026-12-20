import type { LorebookCard, WorldSummary } from '@/api/types'

export type LorebookGroupKind = 'current_world' | 'world' | 'global' | 'session' | 'unbound'

export interface LorebookBindingLike {
  scope_kind?: string
  scope_id?: string
  role?: string
}

export interface AnnotatedLorebook {
  book: LorebookCard
  groupKey: string
  groupKind: LorebookGroupKind
  worldId: string
  worldName: string
  allWorldNames: string[]
  isPrimary: boolean
  entryCount: number | null
  description: string
}

export interface LorebookGroup {
  key: string
  kind: LorebookGroupKind
  worldId: string
  worldName: string
  books: AnnotatedLorebook[]
}

function worldMapOf(worlds: WorldSummary[]): Map<string, string> {
  const map = new Map<string, string>()
  for (const w of worlds) {
    const id = String(w.world_id || w.id || '').trim()
    if (!id) continue
    const label = String(w.name || w.world_name || id).trim()
    map.set(id, label)
  }
  return map
}

function rawBindingsOf(book: LorebookCard): LorebookBindingLike[] {
  const rec = book as unknown as Record<string, unknown>
  if (!Array.isArray(rec.bindings)) return []
  return rec.bindings.filter((b): b is LorebookBindingLike => Boolean(b && typeof b === 'object'))
}

export function annotateLorebook(
  book: LorebookCard,
  worldMap: Map<string, string>,
  selectedWorldId = '',
): AnnotatedLorebook {
  const rec = book as unknown as Record<string, unknown>
  const bindings = rawBindingsOf(book)
  const worldIds: string[] = []
  let hasGlobal = false
  let hasSessionOrChar = false

  for (const b of bindings) {
    const kind = String(b.scope_kind || '').toLowerCase()
    const sid = String(b.scope_id || '').trim()
    if (kind === 'world' && sid) {
      if (!worldIds.includes(sid)) worldIds.push(sid)
    } else if (kind === 'global') {
      hasGlobal = true
    } else if (kind === 'game' || kind === 'character') {
      hasSessionOrChar = true
    }
  }

  // Fallback to legacy world_id / scope fields if bindings array wasn't hydrated
  const legacyWorldId = String(rec.world_id || '').trim()
  if (!worldIds.length && legacyWorldId) worldIds.push(legacyWorldId)

  const scope = String(rec.scope || '').toLowerCase()
  const isPrimary = Boolean(rec.primary) || bindings.some(b => String(b.role || '') === 'primary')
  const entryCount = typeof rec.entry_count === 'number'
    ? rec.entry_count
    : (typeof rec.entries_count === 'number' ? rec.entries_count : null)
  const description = String(rec.description || '').trim()
  const allWorldNames = worldIds.map(id => worldMap.get(id) || id)

  if (selectedWorldId && worldIds.includes(selectedWorldId)) {
    return {
      book,
      groupKey: `current:${selectedWorldId}`,
      groupKind: 'current_world',
      worldId: selectedWorldId,
      worldName: worldMap.get(selectedWorldId) || selectedWorldId,
      allWorldNames,
      isPrimary,
      entryCount,
      description,
    }
  }
  if (worldIds.length) {
    const primaryWid = worldIds[0]
    return {
      book,
      groupKey: `world:${primaryWid}`,
      groupKind: 'world',
      worldId: primaryWid,
      worldName: worldMap.get(primaryWid) || primaryWid,
      allWorldNames,
      isPrimary,
      entryCount,
      description,
    }
  }
  if (hasGlobal || scope === 'global') {
    return {
      book,
      groupKey: 'global',
      groupKind: 'global',
      worldId: '',
      worldName: '',
      allWorldNames,
      isPrimary,
      entryCount,
      description,
    }
  }
  if (hasSessionOrChar || scope === 'game' || scope === 'character') {
    return {
      book,
      groupKey: 'session',
      groupKind: 'session',
      worldId: '',
      worldName: '',
      allWorldNames,
      isPrimary,
      entryCount,
      description,
    }
  }
  return {
    book,
    groupKey: 'unbound',
    groupKind: 'unbound',
    worldId: '',
    worldName: '',
    allWorldNames,
    isPrimary,
    entryCount,
    description,
  }
}

const GROUP_RANK: Record<LorebookGroupKind, number> = {
  current_world: 0,
  world: 1,
  global: 2,
  session: 3,
  unbound: 4,
}

export function groupLorebooksForCreate(
  books: LorebookCard[],
  worlds: WorldSummary[],
  selectedWorldId = '',
  searchQuery = '',
): LorebookGroup[] {
  const worldMap = worldMapOf(worlds)
  const q = searchQuery.trim().toLowerCase()
  const groups = new Map<string, LorebookGroup>()

  for (const book of books) {
    const item = annotateLorebook(book, worldMap, selectedWorldId)
    if (q) {
      const hay = `${book.name} ${item.description} ${item.worldName} ${item.allWorldNames.join(' ')} ${book.id}`.toLowerCase()
      if (!hay.includes(q)) continue
    }
    let grp = groups.get(item.groupKey)
    if (!grp) {
      grp = {
        key: item.groupKey,
        kind: item.groupKind,
        worldId: item.worldId,
        worldName: item.worldName,
        books: [],
      }
      groups.set(item.groupKey, grp)
    }
    grp.books.push(item)
  }

  for (const grp of groups.values()) {
    grp.books.sort((a, b) => Number(b.isPrimary) - Number(a.isPrimary) || a.book.name.localeCompare(b.book.name))
  }

  return [...groups.values()].sort((a, b) => {
    const diff = GROUP_RANK[a.kind] - GROUP_RANK[b.kind]
    if (diff !== 0) return diff
    return a.worldName.localeCompare(b.worldName)
  })
}

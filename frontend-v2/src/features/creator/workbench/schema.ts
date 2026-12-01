// Schema-driven form model for editing creator JSON without touching source.
// A form only writes the declared field paths; every other key is preserved
// (round-trip safe), so an author never loses data the form does not show.

export type FieldType = 'text' | 'textarea' | 'tags' | 'number' | 'select' | 'toggle' | 'readonly'

export interface FieldDef {
  /** Dot path into the JSON object, e.g. "check_mechanic.critical.success". */
  path: string
  label: string
  type: FieldType
  options?: { value: string; label: string }[]
  min?: number
  max?: number
  placeholder?: string
  /** Render a stored value as display text (e.g. array -> "a, b"). */
  format?: (value: unknown) => string
  /** Parse display text back into the stored value (e.g. "a, b" -> array). */
  parse?: (text: string) => unknown
}

export interface ListFieldDef {
  /** Dot path to the array, e.g. "attributes". */
  path: string
  label: string
  /** Fields within each item (relative dot paths). */
  fields: FieldDef[]
  /** Factory for a new blank row. */
  blank: () => Record<string, unknown>
  /** Stable key for a row, for list rendering. */
  keyOf: (item: Record<string, unknown>, index: number) => string
}

export interface SchemaDescriptor {
  fields: FieldDef[]
  lists: ListFieldDef[]
}

export function cloneJson<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

/** Read a dot path; returns undefined when any segment is missing. */
export function getPath(source: unknown, path: string): unknown {
  let cursor: unknown = source
  for (const key of path.split('.')) {
    if (cursor == null || typeof cursor !== 'object') return undefined
    cursor = (cursor as Record<string, unknown>)[key]
  }
  return cursor
}

/** Set a dot path on a cloned object, creating intermediate objects. Mutates target. */
export function setPath(target: Record<string, unknown>, path: string, value: unknown): void {
  const keys = path.split('.')
  let cursor: Record<string, unknown> = target
  for (let i = 0; i < keys.length - 1; i += 1) {
    const key = keys[i]
    const next = cursor[key]
    if (next == null || typeof next !== 'object' || Array.isArray(next)) {
      cursor[key] = {}
    }
    cursor = cursor[key] as Record<string, unknown>
  }
  cursor[keys[keys.length - 1]] = value
}

export function getArray(source: unknown, path: string): Record<string, unknown>[] {
  const value = getPath(source, path)
  return Array.isArray(value) ? (value as Record<string, unknown>[]) : []
}

/** Apply one declared field edit to a clone of the JSON; unknown keys survive. */
export function applyField(source: Record<string, unknown>, path: string, value: unknown): Record<string, unknown> {
  const next = cloneJson(source)
  setPath(next, path, value)
  return next
}

export function setArrayItem(source: Record<string, unknown>, listPath: string, index: number, item: Record<string, unknown>): Record<string, unknown> {
  const next = cloneJson(source)
  const list = getPath(next, listPath)
  if (Array.isArray(list) && index >= 0 && index < list.length) list[index] = item
  return next
}

export function removeArrayItem(source: Record<string, unknown>, listPath: string, index: number): Record<string, unknown> {
  const next = cloneJson(source)
  const list = getPath(next, listPath)
  if (Array.isArray(list) && index >= 0 && index < list.length) list.splice(index, 1)
  return next
}

export function appendArrayItem(source: Record<string, unknown>, listPath: string, item: Record<string, unknown>): Record<string, unknown> {
  const next = cloneJson(source)
  const list = getPath(next, listPath)
  if (Array.isArray(list)) list.push(item)
  else setPath(next, listPath, [item])
  return next
}
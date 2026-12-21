const rowKeys = new WeakMap<object, string>()
let nextRowKeySeq = 0

/**
 * Returns a stable, non-enumerable Vue `v-for` key for mutable draft row
 * objects without mutating the object or polluting serialized API payloads.
 */
export function stableRowKey(row: unknown, fallbackPrefix = 'row'): string {
  if (row && typeof row === 'object') {
    let id = rowKeys.get(row)
    if (!id) {
      nextRowKeySeq += 1
      id = `${fallbackPrefix}_${nextRowKeySeq}`
      rowKeys.set(row, id)
    }
    return id
  }
  return `${fallbackPrefix}_${String(row ?? '')}`
}

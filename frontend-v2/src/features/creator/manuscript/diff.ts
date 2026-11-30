/** Line diff for manuscript review; no editor or dependency required. */

export type DiffLine = {
  kind: 'same' | 'add' | 'del'
  text: string
  oldLine: number | null
  newLine: number | null
}

export type DiffSummary = { added: number; removed: number }

/** A reviewable agent change to one manuscript file. */
export type ManuscriptDiff = DiffSummary & { path: string; lines: DiffLine[] }

const MAX_LCS_CELLS = 4_000_000

/** Diff two texts line by line; unchanged runs are collapsed by the caller. */
export function diffLines(before: string, after: string): DiffLine[] {
  if (before === after) return sameLines(before)
  const oldLines = before.split('\n')
  const newLines = after.split('\n')

  let head = 0
  while (head < oldLines.length && head < newLines.length && oldLines[head] === newLines[head]) head += 1
  let tail = 0
  while (
    tail < oldLines.length - head && tail < newLines.length - head &&
    oldLines[oldLines.length - 1 - tail] === newLines[newLines.length - 1 - tail]
  ) tail += 1

  const oldMiddle = oldLines.slice(head, oldLines.length - tail)
  const newMiddle = newLines.slice(head, newLines.length - tail)
  const result: DiffLine[] = []
  for (let i = 0; i < head; i += 1) {
    result.push({ kind: 'same', text: oldLines[i], oldLine: i + 1, newLine: i + 1 })
  }
  result.push(...lcsDiff(oldMiddle, newMiddle, head))
  for (let i = 0; i < tail; i += 1) {
    const oldIndex = oldLines.length - tail + i
    const newIndex = newLines.length - tail + i
    result.push({ kind: 'same', text: oldLines[oldIndex], oldLine: oldIndex + 1, newLine: newIndex + 1 })
  }
  return result
}

export function summarize(lines: DiffLine[]): DiffSummary {
  return lines.reduce<DiffSummary>((total, line) => {
    if (line.kind === 'add') total.added += 1
    if (line.kind === 'del') total.removed += 1
    return total
  }, { added: 0, removed: 0 })
}

/** Keep only changed lines plus a little context, like a unified diff body. */
export function changedHunks(lines: DiffLine[], context = 2): DiffLine[] {
  const keep = new Set<number>()
  lines.forEach((line, index) => {
    if (line.kind === 'same') return
    for (let i = Math.max(0, index - context); i <= Math.min(lines.length - 1, index + context); i += 1) keep.add(i)
  })
  return lines.filter((_, index) => keep.has(index))
}

function sameLines(text: string): DiffLine[] {
  return text.split('\n').map((line, index) => ({ kind: 'same', text: line, oldLine: index + 1, newLine: index + 1 }))
}

function lcsDiff(oldLines: string[], newLines: string[], lineOffset: number): DiffLine[] {
  if (!oldLines.length) {
    return newLines.map((text, index) => ({ kind: 'add', text, oldLine: null, newLine: lineOffset + index + 1 }))
  }
  if (!newLines.length) {
    return oldLines.map((text, index) => ({ kind: 'del', text, oldLine: lineOffset + index + 1, newLine: null }))
  }
  if (oldLines.length * newLines.length > MAX_LCS_CELLS) {
    return [
      ...oldLines.map((text, index) => ({ kind: 'del' as const, text, oldLine: lineOffset + index + 1, newLine: null })),
      ...newLines.map((text, index) => ({ kind: 'add' as const, text, oldLine: null, newLine: lineOffset + index + 1 })),
    ]
  }
  // LCS table: table[i][j] = LCS length of oldLines[i:], newLines[j:].
  const rows = oldLines.length + 1
  const cols = newLines.length + 1
  const table = Array.from({ length: rows }, () => new Uint32Array(cols))
  for (let i = oldLines.length - 1; i >= 0; i -= 1) {
    for (let j = newLines.length - 1; j >= 0; j -= 1) {
      table[i][j] = oldLines[i] === newLines[j]
        ? table[i + 1][j + 1] + 1
        : Math.max(table[i + 1][j], table[i][j + 1])
    }
  }
  const result: DiffLine[] = []
  let i = 0
  let j = 0
  while (i < oldLines.length && j < newLines.length) {
    if (oldLines[i] === newLines[j]) {
      result.push({ kind: 'same', text: oldLines[i], oldLine: lineOffset + i + 1, newLine: lineOffset + j + 1 })
      i += 1
      j += 1
    } else if (table[i + 1][j] >= table[i][j + 1]) {
      result.push({ kind: 'del', text: oldLines[i], oldLine: lineOffset + i + 1, newLine: null })
      i += 1
    } else {
      result.push({ kind: 'add', text: newLines[j], oldLine: null, newLine: lineOffset + j + 1 })
      j += 1
    }
  }
  while (i < oldLines.length) {
    result.push({ kind: 'del', text: oldLines[i], oldLine: lineOffset + i + 1, newLine: null })
    i += 1
  }
  while (j < newLines.length) {
    result.push({ kind: 'add', text: newLines[j], oldLine: null, newLine: lineOffset + j + 1 })
    j += 1
  }
  return result
}
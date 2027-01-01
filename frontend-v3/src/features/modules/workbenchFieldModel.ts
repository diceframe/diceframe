import type { WorkbenchPatchOp } from './api'

export type WorkbenchFieldKind = 'text' | 'number' | 'boolean' | 'json'
export type WorkbenchBadgeVariant = 'neutral' | 'info' | 'success' | 'warning' | 'danger' | 'accent'

export interface WorkbenchFieldEntry {
  key: string
  label: string
  path: Array<string | number>
  kind: WorkbenchFieldKind
  text: string
  checked: boolean
  originalText: string
  originalChecked: boolean
  originalCanonical: string
}

export const PROTECTED_TOP_KEYS = new Set(['plan_version', 'runtime', 'profile'])
export const MAX_SECTION_ENTRIES = 120

export function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function stableStringify(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map(item => stableStringify(item)).join(',')}]`
  }
  if (isPlainRecord(value)) {
    const keys = Object.keys(value).sort()
    return `{${keys.map(key => `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(',')}}`
  }
  const encoded = JSON.stringify(value)
  return encoded === undefined ? 'null' : encoded
}

function jsonText(value: unknown): string {
  if (value === undefined) return '{}'
  const text = JSON.stringify(value, null, 2)
  return text === undefined ? 'null' : text
}

function primitiveKind(value: unknown): WorkbenchFieldKind {
  if (typeof value === 'boolean') return 'boolean'
  if (typeof value === 'number') return 'number'
  if (typeof value === 'string') return 'text'
  return 'json'
}

function makeEntry(path: Array<string | number>, label: string, value: unknown): WorkbenchFieldEntry {
  const kind = primitiveKind(value)
  return {
    key: path.map(String).join('.'),
    label,
    path,
    kind,
    text: kind === 'json' ? jsonText(value) : kind === 'boolean' ? '' : String(value ?? ''),
    checked: kind === 'boolean' ? Boolean(value) : false,
    originalText: kind === 'json' ? jsonText(value) : kind === 'boolean' ? '' : String(value ?? ''),
    originalChecked: kind === 'boolean' ? Boolean(value) : false,
    originalCanonical: stableStringify(value),
  }
}

/**
 * Build editable leaf rows for one profile section without rule-specific keys.
 *
 * Top-level primitives map to themselves. Plain-object values are expanded one
 * level into `field.subKey` rows so leaf edits patch `["field", "subKey"]` and
 * never touch sibling keys; arrays / nested objects / missing values fall back
 * to a JSON value editor patched at a parent path known to exist.
 */
export function sectionFieldEntries(plan: Record<string, unknown>, fields: string[]): WorkbenchFieldEntry[] {
  const sourceKeys = fields.length ? fields : Object.keys(plan)
  const keys = Array.from(new Set(sourceKeys)).filter(key => !PROTECTED_TOP_KEYS.has(key))
  const entries: WorkbenchFieldEntry[] = []
  for (const key of keys) {
    const value = plan[key]
    if (isPlainRecord(value)) {
      for (const [subKey, subValue] of Object.entries(value)) {
        entries.push(makeEntry([key, subKey], `${key}.${subKey}`, subValue))
        if (entries.length >= MAX_SECTION_ENTRIES) return entries
      }
    } else {
      entries.push(makeEntry([key], key, value))
      if (entries.length >= MAX_SECTION_ENTRIES) return entries
    }
  }
  return entries
}

export function buildPatchOpsFromEntries(entries: WorkbenchFieldEntry[]): {
  ops: WorkbenchPatchOp[]
  errors: Record<string, string>
} {
  const ops: WorkbenchPatchOp[] = []
  const errors: Record<string, string> = {}
  for (const entry of entries) {
    if (entry.kind === 'boolean') {
      if (entry.checked !== entry.originalChecked) {
        ops.push({ op: 'set', path: entry.path, value: entry.checked })
      }
      continue
    }
    if (entry.kind === 'text') {
      if (entry.text !== entry.originalText) {
        ops.push({ op: 'set', path: entry.path, value: entry.text })
      }
      continue
    }
    if (entry.kind === 'number') {
      if (entry.text === entry.originalText) continue
      const num = Number(entry.text.trim())
      if (!entry.text.trim() || !Number.isFinite(num)) {
        errors[entry.key] = 'importWorkbenchInvalidNumber'
        continue
      }
      if (num !== Number(entry.originalText)) {
        ops.push({ op: 'set', path: entry.path, value: num })
      }
      continue
    }
    try {
      const parsed: unknown = JSON.parse(entry.text)
      if (stableStringify(parsed) !== entry.originalCanonical) {
        ops.push({ op: 'set', path: entry.path, value: parsed })
      }
    } catch {
      errors[entry.key] = 'importWorkbenchInvalidJson'
    }
  }
  return { ops, errors }
}

export function statusBadgeVariant(status: string): WorkbenchBadgeVariant {
  switch (status) {
    case 'ready': return 'success'
    case 'needs_fix': return 'warning'
    case 'reviewing': return 'info'
    default: return 'neutral'
  }
}

export function statusLabelKey(status: string): string {
  switch (status) {
    case 'draft': return 'importWorkbenchStatusDraft'
    case 'needs_fix': return 'importWorkbenchStatusNeedsFix'
    case 'reviewing': return 'importWorkbenchStatusReviewing'
    case 'ready': return 'importWorkbenchStatusReady'
    default: return 'importWorkbenchStatusUnknown'
  }
}

export function shortDigest(digest: string): string {
  return digest.replace(/^sha256:/, '').slice(0, 12)
}

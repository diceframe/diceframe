/**
 * Round-trip-safe schema form engine for Creator Studio JSON documents.
 * Only edits declared field paths; unknown/internal keys always survive untouched.
 */

export type FieldType = 'text' | 'textarea' | 'tags' | 'number' | 'select' | 'toggle' | 'readonly'

export interface FieldDef {
  path: string
  label: string
  type: FieldType
  options?: Array<{ value: string; label: string }>
  min?: number
  max?: number
  placeholder?: string
}

export interface ListFieldDef {
  path: string
  label: string
  fields: FieldDef[]
  blank: () => Record<string, unknown>
  keyOf: (item: Record<string, unknown>, index: number) => string
}

export interface SchemaDescriptor {
  fields: FieldDef[]
  lists: ListFieldDef[]
}

export interface DeriveOptions {
  translate?: (key: string) => string
  hide?: string[]
  keepInternal?: string[]
  labels?: Record<string, string>
}

const INTERNAL_KEYS = new Set([
  'id',
  'schema_version',
  'content_schema_version',
  'locale_schema_version',
  'spec',
  'kind',
  'source_ref',
  'automation_level',
  'extensions',
  'target',
  'locale',
  'plugin_type',
])

const LONG_TEXT_KEYS = new Set([
  'content',
  'description',
  'summary',
  'intro',
  'notes',
  'text',
  'body',
  'lore',
  'readme',
  'opening_prompt',
  'gm_notes',
  'background',
])

const KEY_TO_I18N: Record<string, string> = {
  name: 'creatorSchemaFieldName',
  title: 'creatorSchemaFieldTitle',
  summary: 'creatorSchemaFieldSummary',
  description: 'description',
  content: 'creatorSchemaFieldContent',
  tags: 'loreTags',
  keys: 'loreTags',
  keywords: 'loreTags',
  type: 'creatorSchemaFieldType',
  audience: 'creatorSchemaFieldAudience',
  path: 'creatorSchemaFieldPath',
  version: 'version',
  author: 'creatorFieldAuthor',
  opening_prompt: 'openingPrompt',
  dice_system: 'creatorRuleDiceSystem',
  hp_formula: 'creatorRuleHpFormula',
  combat_model: 'creatorRuleCombatModel',
  attribute_points: 'creatorRulePointPool',
  max_check_dc: 'creatorRuleMaxDc',
  comparison: 'creatorRuleComparison',
  dice: 'creatorRuleCheckDice',
  success: 'creatorRuleCritSuccess',
  failure: 'creatorRuleCritFailure',
  min: 'creatorSchemaFieldMin',
  max: 'creatorSchemaFieldMax',
  key: 'creatorSchemaFieldKey',
  entries: 'creatorSchemaFieldEntries',
  nodes: 'creatorSchemaFieldNodes',
  chapters: 'creatorSchemaFieldChapters',
  attributes: 'creatorRuleAttributes',
  skills: 'creatorRuleSkills',
}

export function cloneJson<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export function getPath(source: unknown, path: string): unknown {
  let cursor: unknown = source
  for (const key of path.split('.')) {
    if (cursor == null || typeof cursor !== 'object') return undefined
    cursor = (cursor as Record<string, unknown>)[key]
  }
  return cursor
}

export function setPath(target: Record<string, unknown>, path: string, value: unknown): void {
  const keys = path.split('.')
  let cursor: Record<string, unknown> = target
  for (let i = 0; i < keys.length - 1; i += 1) {
    const key = keys[i]!
    const next = cursor[key]
    if (next == null || typeof next !== 'object' || Array.isArray(next)) {
      cursor[key] = {}
    }
    cursor = cursor[key] as Record<string, unknown>
  }
  cursor[keys[keys.length - 1]!] = value
}

export function getArray(source: unknown, path: string): Record<string, unknown>[] {
  const value = getPath(source, path)
  return Array.isArray(value) ? (value as Record<string, unknown>[]) : []
}

export function applyField(source: Record<string, unknown>, path: string, value: unknown): Record<string, unknown> {
  const next = cloneJson(source)
  setPath(next, path, value)
  return next
}

export function setArrayItem(
  source: Record<string, unknown>,
  listPath: string,
  index: number,
  item: Record<string, unknown>,
): Record<string, unknown> {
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

export function appendArrayItem(
  source: Record<string, unknown>,
  listPath: string,
  item: Record<string, unknown>,
): Record<string, unknown> {
  const next = cloneJson(source)
  const list = getPath(next, listPath)
  if (Array.isArray(list)) list.push(item)
  else setPath(next, listPath, [item])
  return next
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function isScalarArray(value: unknown[]): boolean {
  return value.every(item => typeof item === 'string' || typeof item === 'number')
}

function scalarFieldType(key: string, val: unknown): FieldType {
  if (typeof val === 'number') return 'number'
  if (typeof val === 'boolean') return 'toggle'
  return LONG_TEXT_KEYS.has(key) ? 'textarea' : 'text'
}

function labelFor(key: string, opts: DeriveOptions): string {
  if (opts.labels?.[key]) return opts.labels[key]!
  const i18nKey = KEY_TO_I18N[key]
  if (i18nKey && opts.translate) {
    const resolved = opts.translate(i18nKey)
    if (resolved && resolved !== i18nKey) return resolved
  }
  return key.replace(/_/g, ' ')
}

function isHidden(key: string, opts: DeriveOptions): boolean {
  if (opts.keepInternal?.includes(key)) return false
  return INTERNAL_KEYS.has(key) || Boolean(opts.hide?.includes(key))
}

function collectFields(
  value: Record<string, unknown>,
  prefix: string,
  opts: DeriveOptions,
  out: FieldDef[],
): void {
  for (const [key, val] of Object.entries(value)) {
    if (isHidden(key, opts)) continue
    const path = prefix ? `${prefix}.${key}` : key
    if (isPlainObject(val)) {
      collectFields(val, path, opts, out)
      continue
    }
    if (Array.isArray(val) || val === null || val === undefined) continue
    out.push({ path, label: labelFor(key, opts), type: scalarFieldType(key, val) })
  }
}

function listFrom(items: Record<string, unknown>[], key: string, opts: DeriveOptions): ListFieldDef {
  const sample = items.find(isPlainObject) || {}
  const fields: FieldDef[] = []
  for (const [itemKey, itemVal] of Object.entries(sample)) {
    if (isHidden(itemKey, opts)) continue
    if (Array.isArray(itemVal)) {
      if (isScalarArray(itemVal)) {
        fields.push({ path: itemKey, label: labelFor(itemKey, opts), type: 'tags' })
      }
      continue
    }
    if (isPlainObject(itemVal) || itemVal === null || itemVal === undefined) continue
    fields.push({ path: itemKey, label: labelFor(itemKey, opts), type: scalarFieldType(itemKey, itemVal) })
  }
  return {
    path: key,
    label: labelFor(key, opts),
    keyOf: (item, idx) => String(item.id ?? item.key ?? item.name ?? idx),
    blank: () => Object.fromEntries(
      fields.map(f => [f.path, f.type === 'number' ? 0 : f.type === 'toggle' ? false : f.type === 'tags' ? [] : '']),
    ),
    fields,
  }
}

export function descriptorFromValue(value: Record<string, unknown>, opts: DeriveOptions = {}): SchemaDescriptor {
  const fields: FieldDef[] = []
  const lists: ListFieldDef[] = []
  for (const [key, val] of Object.entries(value || {})) {
    if (isHidden(key, opts)) continue
    if (Array.isArray(val)) {
      if (val.length && val.every(isPlainObject)) {
        lists.push(listFrom(val as Record<string, unknown>[], key, opts))
      } else if (val.length && isScalarArray(val)) {
        fields.push({ path: key, label: labelFor(key, opts), type: 'tags' })
      }
      continue
    }
    if (isPlainObject(val)) {
      collectFields(val, key, opts, fields)
      continue
    }
    if (val === null || val === undefined) continue
    fields.push({ path: key, label: labelFor(key, opts), type: scalarFieldType(key, val) })
  }
  return { fields, lists }
}

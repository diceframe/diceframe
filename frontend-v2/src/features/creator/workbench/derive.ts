// Derive form descriptors automatically from data or JSON Schema, so a format
// change (new/renamed field) shows up in the form without hand-editing a
// descriptor. Unknown keys still round-trip via the engine; internal plumbing
// keys are hidden from authors.

import type { FieldDef, ListFieldDef, SchemaDescriptor } from './schema'

export interface DeriveOptions {
  zh?: boolean
  /** Extra keys to hide, on top of the internal defaults. */
  hide?: string[]
  /** Label overrides by key. */
  labels?: Record<string, string>
  /** Keep this key out even if it looks like a data field. */
  keepInternal?: string[]
}

const INTERNAL_KEYS = new Set([
  'id', 'schema_version', 'content_schema_version', 'locale_schema_version', 'spec',
  'kind', 'source_ref', 'automation_level', 'extensions', 'target', 'locale', 'plugin_type',
])

const LABELS: Record<string, [string, string]> = {
  name: ['名称', 'Name'], title: ['标题', 'Title'], summary: ['简介', 'Summary'],
  description: ['描述', 'Description'], content: ['内容', 'Content'], tags: ['标签', 'Tags'],
  keys: ['关键词', 'Keywords'], type: ['类型', 'Type'], audience: ['读者', 'Audience'],
  path: ['路径', 'Path'], version: ['版本', 'Version'], dice_system: ['骰制', 'Dice system'],
  hp_formula: ['生命公式', 'HP formula'], combat_model: ['战斗模型', 'Combat model'],
  attribute_points: ['点数池', 'Point pool'], max_check_dc: ['最大 DC', 'Max DC'],
  comparison: ['比较方式', 'Comparison'], dice: ['骰', 'Dice'], success: ['大成功', 'Crit success'],
  failure: ['大失败', 'Crit failure'], critical: ['暴击', 'Critical'], check_mechanic: ['检定机制', 'Check mechanic'],
  min: ['最小', 'Min'], max: ['最大', 'Max'], key: ['键', 'Key'], rulebooks: ['资料册', 'Rulebooks'],
  entries: ['条目', 'Entries'], nodes: ['场景节点', 'Scene nodes'], chapters: ['章节', 'Chapters'],
}

function labelFor(key: string, opts: DeriveOptions): string {
  if (opts.labels?.[key]) return opts.labels[key]
  const entry = LABELS[key]
  if (entry) return opts.zh ? entry[0] : entry[1]
  return key
}

function hidden(key: string, opts: DeriveOptions): boolean {
  if (opts.keepInternal?.includes(key)) return false
  return INTERNAL_KEYS.has(key) || Boolean(opts.hide?.includes(key))
}

function scalarType(value: unknown): 'text' | 'number' | 'toggle' {
  if (typeof value === 'number') return 'number'
  if (typeof value === 'boolean') return 'toggle'
  return 'text'
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function isStringArray(value: unknown[]): boolean {
  return value.every(item => typeof item === 'string' || typeof item === 'number')
}

/** Flatten nested scalar objects into dotted-path fields. */
function collectFields(value: Record<string, unknown>, prefix: string, opts: DeriveOptions, out: FieldDef[]): void {
  for (const [key, val] of Object.entries(value)) {
    if (hidden(key, opts)) continue
    const path = prefix ? `${prefix}.${key}` : key
    if (isPlainObject(val)) { collectFields(val, path, opts, out); continue }
    if (Array.isArray(val)) continue
    if (val === null || val === undefined) continue
    out.push({ path, label: labelFor(key, opts), type: scalarType(val) })
  }
}

function listFrom(items: Record<string, unknown>[], key: string, opts: DeriveOptions): ListFieldDef {
  const sample = items.find(isPlainObject) || {}
  const fields: FieldDef[] = []
  for (const [itemKey, itemVal] of Object.entries(sample)) {
    if (hidden(itemKey, opts)) continue
    if (isPlainObject(itemVal) || Array.isArray(itemVal)) {
      // nested arrays/objects inside rows stay source-only for now
      if (Array.isArray(itemVal) && isStringArray(itemVal)) {
        fields.push({
          path: itemKey, label: labelFor(itemKey, opts), type: 'text',
          format: v => Array.isArray(v) ? v.join('、') : String(v ?? ''),
          parse: t => t.split(/[,，、]/).map(s => s.trim()).filter(Boolean),
        })
      }
      continue
    }
    if (itemVal === null || itemVal === undefined) continue
    fields.push({ path: itemKey, label: labelFor(itemKey, opts), type: scalarType(itemVal) })
  }
  return {
    path: key, label: labelFor(key, opts),
    keyOf: (item, index) => String(item.id ?? item.name ?? index),
    blank: () => Object.fromEntries(fields.map(field => [field.path, field.type === 'number' ? 0 : field.type === 'toggle' ? false : ''])),
    fields,
  }
}

/** Build a descriptor by inspecting a concrete JSON value. */
export function descriptorFromValue(value: Record<string, unknown>, opts: DeriveOptions = {}): SchemaDescriptor {
  const fields: FieldDef[] = []
  const lists: ListFieldDef[] = []
  for (const [key, val] of Object.entries(value || {})) {
    if (hidden(key, opts)) continue
    if (Array.isArray(val)) {
      if (val.length && val.every(isPlainObject)) lists.push(listFrom(val as Record<string, unknown>[], key, opts))
      else if (val.length && isStringArray(val)) {
        const sample = val[0]
        fields.push({
          path: key, label: labelFor(key, opts), type: 'text',
          format: v => Array.isArray(v) ? v.join('、') : String(v ?? ''),
          parse: t => t.split(/[,，、]/).map(s => s.trim()).filter(Boolean),
          ...(sample === undefined ? {} : {}),
        })
      }
      // empty arrays are not shown until they have a shape
      continue
    }
    if (isPlainObject(val)) { collectFields(val, key, opts, fields); continue }
    if (val === null || val === undefined) continue
    fields.push({ path: key, label: labelFor(key, opts), type: scalarType(val) })
  }
  return { fields, lists }
}

type JsonSchema = {
  type?: string
  properties?: Record<string, JsonSchema>
  items?: JsonSchema
  enum?: unknown[]
  title?: string
  description?: string
}

/** Build a descriptor from a JSON Schema object (properties / enum / arrays). */
export function schemaToDescriptor(schema: JsonSchema, opts: DeriveOptions = {}): SchemaDescriptor {
  const fields: FieldDef[] = []
  const lists: ListFieldDef[] = []
  const props = schema.properties || {}
  for (const [key, prop] of Object.entries(props)) {
    if (hidden(key, opts)) continue
    const label = prop.title || labelFor(key, opts)
    if (prop.enum && prop.enum.length) {
      fields.push({ path: key, label, type: 'select', options: prop.enum.map(item => ({ value: String(item), label: String(item) })) })
    } else if (prop.type === 'array' && prop.items) {
      if (prop.items.type === 'object' && prop.items.properties) {
        const itemFields: FieldDef[] = []
        for (const [itemKey, itemProp] of Object.entries(prop.items.properties)) {
          if (hidden(itemKey, opts)) continue
          itemFields.push({ path: itemKey, label: itemProp.title || labelFor(itemKey, opts), type: itemProp.type === 'number' ? 'number' : itemProp.type === 'boolean' ? 'toggle' : 'text' })
        }
        lists.push({
          path: key, label,
          keyOf: (item, index) => String(item.id ?? item.name ?? index),
          blank: () => Object.fromEntries(itemFields.map(field => [field.path, field.type === 'number' ? 0 : field.type === 'toggle' ? false : ''])),
          fields: itemFields,
        })
      } else {
        fields.push({ path: key, label, type: 'text', format: v => Array.isArray(v) ? v.join('、') : String(v ?? ''), parse: t => t.split(/[,，、]/).map(s => s.trim()).filter(Boolean) })
      }
    } else {
      fields.push({ path: key, label, type: prop.type === 'number' ? 'number' : prop.type === 'boolean' ? 'toggle' : 'text' })
    }
  }
  return { fields, lists }
}
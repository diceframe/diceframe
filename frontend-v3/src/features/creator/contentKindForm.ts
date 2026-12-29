import { descriptorFromValue, type SchemaDescriptor } from './schemaEngine'

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown> : null
}

export function contentKindForm(
  filePath: string,
  manifestContent: string,
  record: Record<string, unknown>,
  translate: (key: string) => string,
): SchemaDescriptor | null {
  let manifest: Record<string, unknown> | null
  try {
    manifest = asRecord(JSON.parse(manifestContent))
  } catch {
    return null
  }
  const entries = manifest?.declared_contributions
  if (!Array.isArray(entries)) return null

  const matches = entries.map(asRecord).filter(entry =>
    entry?.kind === 'content' && typeof entry.directory === 'string'
      && filePath.startsWith(`${entry.directory.replace(/\/+$/, '')}/`),
  )
  if (!matches.length) return null

  const declaration = matches[0]
  if (matches.length !== 1 || !declaration || !Array.isArray(declaration.keys)
    || typeof declaration.record_id_field !== 'string'
    || Object.hasOwn(record, 'base') || Object.hasOwn(record, 'overrides')) {
    return { fields: [], lists: [] }
  }

  const enums = asRecord(declaration.enums)
  const editable = Object.fromEntries(declaration.keys.flatMap((key: unknown) => {
    if (typeof key !== 'string' || !/^[a-zA-Z0-9_]+$/.test(key)
      || key === declaration.record_id_field || key === '__proto__' || key === 'constructor'
      || !Object.hasOwn(record, key)) return []
    const value = record[key]
    return typeof value === 'string' || typeof value === 'boolean' || typeof value === 'number'
      ? [[key, value]] : []
  }))
  const descriptor = descriptorFromValue(editable, { translate })
  descriptor.fields = descriptor.fields.map(field => {
    const choices = enums?.[field.path]
    if (typeof editable[field.path] !== 'string' || !Array.isArray(choices)
      || !choices.length || !choices.every(value => typeof value === 'string')) return field
    return {
      ...field,
      type: 'select',
      options: [...new Set<string>(choices)].map(value => ({ value, label: value })),
    }
  })
  return descriptor
}

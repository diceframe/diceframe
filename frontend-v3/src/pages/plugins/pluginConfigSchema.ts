import type { AiProvider, PluginInfo } from '@/api/types'

export interface PluginPermissionDetail {
  id: string
  description: string
}

export interface PluginSchemaUiMeta {
  control?: string
  group?: string
  order?: number
  sensitive?: boolean
  options_source?: 'ai_providers' | 'provider_models' | string
  api_format?: string
  provider_ref_field?: string
  enum_labels?: Record<string, string | Record<string, string>>
  [key: string]: unknown
}

export interface PluginSchemaField {
  key: string
  label: string
  description: string
  group: string
  order: number
  type: string
  control: string
  options?: Array<{ value: string; label: string }>
  sensitive: boolean
  defaultValue?: unknown
  minimum?: number
  exclusiveMinimum?: number
  maximum?: number
  minLength?: number
  maxLength?: number
  optionsSource?: string
  apiFormat?: string
  providerRefField?: string
}

export interface PluginFieldSection {
  key: string
  name: string
  fields: PluginSchemaField[]
}

export interface SecretConfigMeta {
  configured?: boolean
  masked?: string
}

export interface PluginConfigModalState {
  id: string
  name: string
  hasEntrypoint: boolean
  hasDocs: boolean
  initialTab?: 'config' | 'docs'
  schema: Record<string, unknown> | null
  values: Record<string, unknown>
  secretMeta: Record<string, SecretConfigMeta>
  rawJson: string
  permissions: string[]
  permissionDetails: PluginPermissionDetail[]
  aiProviders: AiProvider[]
  riskLevel: string
  initiallyEnabled: boolean
}

export interface PluginDetailLike {
  config?: unknown
  schema?: unknown
  config_schema?: unknown
  enabled?: unknown
  risk_level?: unknown
  permission_details?: unknown
  has_entrypoint?: unknown
  docs?: unknown
  permissions?: unknown
}

/** Normalize the plugin detail payload into the modal state consumed by PluginConfigModal. */
export function buildPluginConfigModalState(
  plugin: PluginInfo,
  detail: PluginDetailLike,
  initialTab: 'config' | 'docs',
  aiProviders: AiProvider[],
): PluginConfigModalState {
  const cfg = (detail.config && typeof detail.config === 'object' ? detail.config : {}) as Record<string, unknown>
  const rawSchema = (detail.schema && typeof detail.schema === 'object'
    ? detail.schema
    : (detail.config_schema && typeof detail.config_schema === 'object' ? detail.config_schema : null)) as Record<string, unknown> | null
  const { editableValues, secretMeta } = extractSecretMeta(cfg, rawSchema)
  const rawPermDetails = Array.isArray(detail.permission_details) ? detail.permission_details : []
  const permissionDetails: PluginPermissionDetail[] = rawPermDetails
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map(item => ({ id: String(item.id || ''), description: String(item.description || item.id || '') }))
    .filter(item => item.id)
  const rawRiskLevel = typeof detail.risk_level === 'string' ? detail.risk_level : plugin.risk_level
  const riskLevel = typeof rawRiskLevel === 'string' ? rawRiskLevel : ''
  const initiallyEnabled = typeof detail.enabled === 'boolean'
    ? detail.enabled
    : Boolean(plugin.enabled ?? editableValues.enabled)
  return {
    id: plugin.id,
    name: plugin.name,
    hasEntrypoint: Boolean(detail.has_entrypoint ?? plugin.has_entrypoint),
    hasDocs: Boolean(detail.docs || (plugin as unknown as Record<string, unknown>).docs),
    initialTab,
    schema: rawSchema,
    values: editableValues,
    secretMeta,
    rawJson: JSON.stringify(editableValues, null, 2),
    permissions: Array.isArray(detail.permissions) ? detail.permissions.map(String) : (Array.isArray(plugin.permissions) ? plugin.permissions : []),
    permissionDetails,
    aiProviders,
    riskLevel,
    initiallyEnabled,
  }
}

/**
 * Enabling a sandbox-risk plugin (author mechanics code) needs an explicit
 * confirmation dialog: only the false->true transition on a sandbox pack.
 */
export function needsSandboxEnableConfirmation(input: {
  riskLevel: string
  initiallyEnabled: boolean
  nextEnabled: unknown
}): boolean {
  return input.riskLevel === 'sandbox' && !input.initiallyEnabled && input.nextEnabled === true
}

/** Attach the server-required literal confirmation flag for a sandbox enable. */
export function withSandboxConfirmation(
  payload: Record<string, unknown>,
): Record<string, unknown> {
  return { ...payload, confirm_sandbox: true }
}

function localizedOverlay(def: Record<string, unknown>, locale: string): Record<string, unknown> {
  const i18n = def.i18n
  if (!i18n || typeof i18n !== 'object') return {}
  const map = i18n as Record<string, unknown>
  const exact = map[locale]
  if (exact && typeof exact === 'object') return exact as Record<string, unknown>
  const lang = locale.split('-')[0] || ''
  if (lang && lang !== 'zh' && map[lang] && typeof map[lang] === 'object') {
    return map[lang] as Record<string, unknown>
  }
  if (lang && lang !== 'zh' && map.en && typeof map.en === 'object') {
    return map.en as Record<string, unknown>
  }
  return {}
}

function resolveEnumLabel(
  raw: string,
  enumLabels: Record<string, string | Record<string, string>> | undefined,
  locale: string,
): string {
  const entry = enumLabels?.[raw]
  if (!entry) return raw
  if (typeof entry === 'string') return entry
  if (entry[locale]) return entry[locale]
  const lang = locale.split('-')[0] || ''
  if (lang === 'zh' && entry['zh-CN']) return entry['zh-CN']
  if (lang !== 'zh' && entry.en) return entry.en
  return entry['zh-CN'] || entry.en || raw
}

export function extractSecretMeta(
  config: Record<string, unknown>,
  schema: Record<string, unknown> | null,
): { editableValues: Record<string, unknown>; secretMeta: Record<string, SecretConfigMeta> } {
  const propsObj = (schema?.properties && typeof schema.properties === 'object'
    ? schema.properties
    : {}) as Record<string, Record<string, unknown>>
  const editableValues: Record<string, unknown> = {}
  const secretMeta: Record<string, SecretConfigMeta> = {}

  for (const [key, val] of Object.entries(config)) {
    const def = propsObj[key]
    const ui = (def?.ui && typeof def.ui === 'object' ? def.ui : {}) as PluginSchemaUiMeta
    const isSecret = Boolean(ui.sensitive || ui.control === 'secret' || def?.sensitive || def?.format === 'password')
    if (isSecret && val && typeof val === 'object' && !Array.isArray(val)) {
      const rec = val as SecretConfigMeta
      secretMeta[key] = { configured: Boolean(rec.configured), masked: String(rec.masked || '') }
      editableValues[key] = ''
    } else {
      editableValues[key] = val
    }
  }
  return { editableValues, secretMeta }
}

export function parseSchemaFields(
  schema: Record<string, unknown> | null,
  values: Record<string, unknown>,
  locale: string,
): PluginSchemaField[] {
  const propsObj = (schema?.properties && typeof schema.properties === 'object'
    ? schema.properties
    : null) as Record<string, Record<string, unknown>> | null

  if (propsObj && Object.keys(propsObj).length > 0) {
    return Object.entries(propsObj)
      .map(([key, def]) => {
        const ui = (def.ui && typeof def.ui === 'object' ? def.ui : {}) as PluginSchemaUiMeta
        const ov = localizedOverlay(def, locale)
        const type = String(def.type || 'string')
        const control = String(ui.control || (type === 'boolean' ? 'switch' : type === 'array' ? 'string-list' : 'text'))
        const sensitive = Boolean(ui.sensitive || control === 'secret' || def.sensitive || def.format === 'password')
        const rawEnum = Array.isArray(def.enum) ? def.enum.map(String) : undefined
        const options = rawEnum?.map(val => ({
          value: val,
          label: resolveEnumLabel(val, ui.enum_labels, locale),
        }))
        return {
          key,
          label: String(ov.title || def.title || def.label || key),
          description: String(ov.description || def.description || ''),
          group: String(ov.group || ui.group || '').trim(),
          order: Number(ui.order ?? 0),
          type,
          control,
          options,
          sensitive,
          defaultValue: def.default,
          minimum: typeof def.minimum === 'number' ? def.minimum : undefined,
          exclusiveMinimum: typeof def.exclusiveMinimum === 'number' ? def.exclusiveMinimum : undefined,
          maximum: typeof def.maximum === 'number' ? def.maximum : undefined,
          minLength: typeof def.minLength === 'number' ? def.minLength : undefined,
          maxLength: typeof def.maxLength === 'number' ? def.maxLength : undefined,
          optionsSource: typeof ui.options_source === 'string' ? ui.options_source : undefined,
          apiFormat: typeof ui.api_format === 'string' ? ui.api_format : undefined,
          providerRefField: typeof ui.provider_ref_field === 'string' ? ui.provider_ref_field : undefined,
        }
      })
      .sort((a, b) => a.order - b.order)
  }

  // Fallback when a plugin declares no schema at all
  return Object.entries(values)
    .filter(([, val]) => val === null || Array.isArray(val) || typeof val !== 'object')
    .map(([key, val], idx) => ({
      key,
      label: key,
      description: '',
      group: '',
      order: idx,
      type: Array.isArray(val) ? 'array' : typeof val === 'boolean' ? 'boolean' : typeof val === 'number' ? 'number' : 'string',
      control: Array.isArray(val) ? 'string-list' : typeof val === 'boolean' ? 'switch' : 'text',
      sensitive: /key|token|secret|password/i.test(key),
    }))
}

export function groupSchemaFields(fields: PluginSchemaField[]): PluginFieldSection[] {
  const sections: PluginFieldSection[] = []
  for (const field of fields) {
    const current = sections[sections.length - 1]
    if (current && current.name === field.group) {
      current.fields.push(field)
    } else {
      sections.push({
        key: `${field.group || 'default'}:${field.key}`,
        name: field.group,
        fields: [field],
      })
    }
  }
  return sections
}

export function parseStringList(input: string): string[] {
  return Array.from(new Set(input.split(/[\n,]+/).map(item => item.trim()).filter(Boolean)))
}

export function formatStringList(val: unknown): string {
  return Array.isArray(val) ? val.map(String).join('\n') : ''
}

export function validatePluginConfigFields(
  fields: PluginSchemaField[],
  values: Record<string, unknown>,
  t: (key: string, params?: Record<string, unknown>) => string,
): string {
  for (const f of fields) {
    const raw = values[f.key] ?? f.defaultValue
    if (f.type === 'number' || f.type === 'integer') {
      const numeric = Number(raw)
      if (raw !== '' && raw !== null && raw !== undefined && Number.isFinite(numeric)) {
        if (f.exclusiveMinimum !== undefined && numeric <= f.exclusiveMinimum) {
          return t('validationGreaterThan', { field: f.label, value: f.exclusiveMinimum })
        }
        if (f.minimum !== undefined && numeric < f.minimum) {
          return t('validationAtLeast', { field: f.label, value: f.minimum })
        }
        if (f.maximum !== undefined && numeric > f.maximum) {
          return t('validationAtMost', { field: f.label, value: f.maximum })
        }
      }
    }
    if (f.type === 'string' && !f.sensitive) {
      const text = String(raw ?? '')
      if (f.minLength !== undefined && text.length > 0 && text.length < f.minLength) {
        return t('validationMinLength', { field: f.label, value: f.minLength })
      }
      if (f.maxLength !== undefined && text.length > f.maxLength) {
        return t('validationMaxLength', { field: f.label, value: f.maxLength })
      }
    }
  }
  return ''
}

export function buildPluginConfigPayload(
  fields: PluginSchemaField[],
  values: Record<string, unknown>,
): Record<string, unknown> {
  const payload: Record<string, unknown> = {}
  const fieldByKey = new Map(fields.map(f => [f.key, f]))
  const keys = fields.length ? fields.map(f => f.key) : Object.keys(values)

  for (const key of keys) {
    const field = fieldByKey.get(key)
    const raw = values[key] !== undefined ? values[key] : field?.defaultValue
    if (field?.sensitive && (raw === '' || raw === null || raw === undefined)) {
      continue
    }
    if (field && (field.type === 'number' || field.type === 'integer')) {
      if (typeof raw === 'string' && raw.trim() !== '') {
        const n = Number(raw)
        if (Number.isFinite(n)) {
          payload[key] = field.type === 'integer' ? Math.trunc(n) : n
          continue
        }
      }
    }
    if (field && (field.type === 'array' || field.control === 'string-list')) {
      payload[key] = Array.isArray(raw) ? raw.map(String) : parseStringList(String(raw ?? ''))
      continue
    }
    if (field?.type === 'object' && typeof raw === 'string' && raw.trim()) {
      payload[key] = JSON.parse(raw)
      continue
    }
    payload[key] = raw
  }
  return payload
}

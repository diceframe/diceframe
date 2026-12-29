import { describe, expect, it } from 'vitest'
import {
  buildPluginConfigModalState,
  buildPluginConfigPayload,
  extractSecretMeta,
  groupSchemaFields,
  needsSandboxEnableConfirmation,
  parseSchemaFields,
  validatePluginConfigFields,
  withSandboxConfirmation,
} from '../pluginConfigSchema'

const napcatLikeSchema = {
  type: 'object',
  properties: {
    group_list_mode: {
      type: 'string',
      title: '群聊名单模式',
      description: '名单模式说明',
      enum: ['whitelist', 'blacklist'],
      default: 'whitelist',
      ui: {
        control: 'select',
        group: '聊天过滤',
        order: 190,
        enum_labels: {
          whitelist: { 'zh-CN': '白名单（仅名单内）', en: 'Whitelist (listed only)' },
          blacklist: { 'zh-CN': '黑名单（屏蔽名单内）', en: 'Blacklist (ignore listed)' },
        },
      },
      i18n: { en: { title: 'Group List Mode', group: 'Chat Filtering', description: 'List mode help' } },
    },
    token: {
      type: 'string',
      title: '访问令牌',
      description: '与 NapCat 一致',
      ui: { control: 'secret', sensitive: true, group: 'NapCat 连接', order: 40 },
      i18n: { en: { title: 'Access Token', group: 'NapCat Connection' } },
    },
    port: {
      type: 'integer',
      title: '端口',
      default: 3001,
      minimum: 1,
      ui: { control: 'number', group: 'NapCat 连接', order: 30 },
    },
    group_list: {
      type: 'array',
      title: '群聊名单',
      default: [],
      ui: { control: 'string-list', group: '聊天过滤', order: 200 },
    },
  },
}

describe('pluginConfigSchema', () => {
  it('parses localized titles, groups, enum labels, and sorts by ui.order', () => {
    const zhFields = parseSchemaFields(napcatLikeSchema, {}, 'zh-CN')
    expect(zhFields.map(f => f.key)).toEqual(['port', 'token', 'group_list_mode', 'group_list'])
    expect(zhFields[0]?.label).toBe('端口')
    expect(zhFields[2]?.options?.[0]?.label).toBe('白名单（仅名单内）')

    const sections = groupSchemaFields(zhFields)
    expect(sections.map(s => s.name)).toEqual(['NapCat 连接', '聊天过滤'])

    const enFields = parseSchemaFields(napcatLikeSchema, {}, 'en')
    expect(enFields[1]?.label).toBe('Access Token')
    expect(enFields[2]?.label).toBe('Group List Mode')
    expect(enFields[2]?.group).toBe('Chat Filtering')
    expect(enFields[2]?.options?.[0]?.label).toBe('Whitelist (listed only)')
  })

  it('preserves masked secrets when left blank and parses string lists + numeric bounds', () => {
    const { editableValues, secretMeta } = extractSecretMeta(
      { port: 3001, token: { configured: true, masked: '***9999' }, group_list: ['12345'] },
      napcatLikeSchema,
    )
    expect(secretMeta.token).toEqual({ configured: true, masked: '***9999' })
    expect(editableValues.token).toBe('')

    const fields = parseSchemaFields(napcatLikeSchema, editableValues, 'zh-CN')
    const payload = buildPluginConfigPayload(fields, {
      ...editableValues,
      port: '3002',
      group_list: '111\n222, 111\n',
    })
    expect('token' in payload).toBe(false)
    expect(payload.port).toBe(3002)
    expect(payload.group_list).toEqual(['111', '222'])

    const err = validatePluginConfigFields(fields, { port: 0 }, (k, p) => `${k}:${p?.field}:${p?.value}`)
    expect(err).toBe('validationAtLeast:端口:1')
  })

  it('builds modal state from plugin detail with schema fallback and permissions', () => {
    const state = buildPluginConfigModalState(
      { id: 'p1', name: 'Plugin One', has_entrypoint: true, permissions: ['net'], docs: true },
      {
        config: { token: { configured: true, masked: '***1' }, port: 3001 },
        config_schema: napcatLikeSchema,
        permissions: ['read'],
        permission_details: [{ id: 'read', description: 'Read data' }, { id: '' }, 'skip'],
      },
      'docs',
      [],
    )
    expect(state.id).toBe('p1')
    expect(state.name).toBe('Plugin One')
    expect(state.initialTab).toBe('docs')
    expect(state.hasEntrypoint).toBe(true)
    expect(state.hasDocs).toBe(true)
    expect(state.schema).toBe(napcatLikeSchema)
    expect(state.values.token).toBe('')
    expect(state.secretMeta.token?.configured).toBe(true)
    expect(state.permissions).toEqual(['read'])
    expect(state.permissionDetails).toEqual([{ id: 'read', description: 'Read data' }])
    expect(state.rawJson).toContain('"port": 3001')
  })

  it('maps sandbox risk level and initial enabled state from plugin detail', () => {
    const schema = {
      type: 'object',
      properties: { enabled: { type: 'boolean', title: 'Enabled', default: false } },
    }
    const sandbox = buildPluginConfigModalState(
      { id: 'mechanics-demo', name: 'Mechanics Demo', permissions: ['mechanics.execute'] },
      { config: { enabled: false }, schema, enabled: false, risk_level: 'sandbox' },
      'config',
      [],
    )
    expect(sandbox.riskLevel).toBe('sandbox')
    expect(sandbox.initiallyEnabled).toBe(false)

    const declarative = buildPluginConfigModalState(
      { id: 'plain', name: 'Plain', enabled: true },
      { config: { enabled: true }, schema },
      'config',
      [],
    )
    expect(declarative.riskLevel).toBe('')
    expect(declarative.initiallyEnabled).toBe(true)
  })

  it('requires confirmation only for false->true on a sandbox plugin', () => {
    expect(needsSandboxEnableConfirmation({
      riskLevel: 'sandbox', initiallyEnabled: false, nextEnabled: true,
    })).toBe(true)
    expect(needsSandboxEnableConfirmation({
      riskLevel: 'sandbox', initiallyEnabled: true, nextEnabled: true,
    })).toBe(false)
    expect(needsSandboxEnableConfirmation({
      riskLevel: 'sandbox', initiallyEnabled: false, nextEnabled: false,
    })).toBe(false)
    expect(needsSandboxEnableConfirmation({
      riskLevel: 'declarative', initiallyEnabled: false, nextEnabled: true,
    })).toBe(false)
    expect(needsSandboxEnableConfirmation({
      riskLevel: 'sandbox', initiallyEnabled: false, nextEnabled: 'true',
    })).toBe(false)
    expect(withSandboxConfirmation({ enabled: true })).toEqual({
      enabled: true, confirm_sandbox: true,
    })
  })
})

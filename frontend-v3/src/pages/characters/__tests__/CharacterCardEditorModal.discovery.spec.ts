/* eslint-disable vue/one-component-per-file */
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  characterSchema: vi.fn(),
  discoverRuleBuilder: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn(), confirm: vi.fn() },
}))

vi.mock('@/api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/endpoints')>()
  return {
    ...actual,
    charactersApi: {
      ...actual.charactersApi,
      characterSchema: (...args: unknown[]) => mocks.characterSchema(...args),
    },
  }
})

vi.mock('@/features/rulesets/builderHelper', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/features/rulesets/builderHelper')>()
  return {
    ...actual,
    discoverRuleBuilder: (...args: unknown[]) => mocks.discoverRuleBuilder(...args),
  }
})

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => mocks.toast,
}))

import CharacterCardEditorModal from '../CharacterCardEditorModal.vue'
import { useAppLocale } from '@/lib/i18n'

const ModalStub = defineComponent({
  name: 'DfModal',
  props: { open: { type: Boolean, default: false }, title: { type: String, default: '' } },
  emits: ['close', 'update:open'],
  template: '<div><slot /><slot name="footer" /></div>',
})

const stubs = {
  DfModal: ModalStub,
  AuthoritativeCharacterBuilder: true,
  GenericCharacterBuilder: true,
  AdvancementWorkbenchHost: { template: '<div />' },
  PortraitPickerModal: true,
  CharacterItemsEditor: true,
  VoicePicker: true,
  RoleplayProfileEditor: true,
  CardAuthoritativeSummaryBar: true,
  StartingLevelAdvanceHost: true,
  PersonaProfileEditor: true,
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((res) => { resolve = res })
  return { promise, resolve }
}

const emptyDiscovery = { supported: false, quickPresets: [], genericChoices: null }
const discoveryWithPreset = (name: string) => ({
  supported: false,
  genericChoices: null,
  quickPresets: [{ id: name, name, summary: '', draft: {} }],
})

describe('CharacterCardEditorModal rule discovery race', () => {
  beforeEach(() => {
    mocks.characterSchema.mockReset()
    mocks.discoverRuleBuilder.mockReset()
    useAppLocale().locale.value = 'zh-CN'
  })

  it('discards a slower response for the rule the user already left', async () => {
    const schemaA = deferred<Record<string, unknown>>()
    const discoveryA = deferred<ReturnType<typeof discoveryWithPreset>>()
    const schemaB = deferred<Record<string, unknown>>()
    const discoveryB = deferred<ReturnType<typeof discoveryWithPreset>>()
    mocks.characterSchema.mockImplementation((ruleId: string) => (
      ruleId === 'rule-a' ? schemaA.promise : schemaB.promise
    ))
    mocks.discoverRuleBuilder.mockImplementation((ruleId: string) => (
      ruleId === 'rule-a' ? discoveryA.promise : discoveryB.promise
    ))

    const wrapper = mount(CharacterCardEditorModal, {
      props: {
        card: { character_name: 'New Hero', rule_id: 'rule-a' } as never,
        rules: [
          { rule_id: 'rule-a', name: 'Rule A' },
          { rule_id: 'rule-b', name: 'Rule B' },
        ] as never,
      },
      global: { stubs },
      attachTo: document.body,
    })
    await flushPromises()

    // Switch to rule B while rule A is still loading.
    const select = wrapper.find('select')
    expect(select.exists()).toBe(true)
    await select.setValue('rule-b')

    schemaB.resolve({ rule_attrs: [], rule_attrs_total: null, rule_meta: {} })
    await flushPromises()
    discoveryB.resolve(discoveryWithPreset('Preset B'))
    await flushPromises()
    expect(wrapper.text()).toContain('Preset B')

    // Rule A's older responses arrive last: neither its schema nor its
    // presets may replace rule B's choices.
    schemaA.resolve({ rule_attrs: [], rule_attrs_total: null, rule_meta: {} })
    await flushPromises()
    discoveryA.resolve(discoveryWithPreset('Preset A'))
    await flushPromises()
    expect(wrapper.text()).toContain('Preset B')
    expect(wrapper.text()).not.toContain('Preset A')
    wrapper.unmount()
  })

  it('keeps the user-chosen preset when discovery finishes later', async () => {
    const schemaA = deferred<Record<string, unknown>>()
    const discoveryA = deferred<ReturnType<typeof discoveryWithPreset>>()
    mocks.characterSchema.mockReturnValue(schemaA.promise)
    mocks.discoverRuleBuilder.mockReturnValue(discoveryA.promise)

    const wrapper = mount(CharacterCardEditorModal, {
      props: {
        card: { character_name: 'New Hero', rule_id: 'rule-a' } as never,
        rules: [{ rule_id: 'rule-a', name: 'Rule A' }] as never,
      },
      global: { stubs },
      attachTo: document.body,
    })
    schemaA.resolve({ rule_attrs: [], rule_attrs_total: null, rule_meta: {} })
    await flushPromises()
    // Some other rule's discovery state is already present in the DOM.
    discoveryA.resolve(discoveryWithPreset('Preset Default'))
    await flushPromises()
    expect(wrapper.text()).toContain('Preset Default')
    const presetButton = wrapper.findAll('button').find(b => b.text().includes('Preset Default'))
    expect(presetButton).toBeTruthy()
    await presetButton!.trigger('click')
    expect(wrapper.text()).toContain('Preset Default')
    wrapper.unmount()
  })
})

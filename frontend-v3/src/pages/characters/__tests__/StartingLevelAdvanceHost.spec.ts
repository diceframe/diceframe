/* eslint-disable vue/one-component-per-file */
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const createCard = vi.hoisted(() => vi.fn())
const characterSchema = vi.hoisted(() => vi.fn())
const discoverRuleBuilder = vi.hoisted(() => vi.fn())
const toastSuccess = vi.hoisted(() => vi.fn())
const toastError = vi.hoisted(() => vi.fn())

vi.mock('@/api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/endpoints')>()
  return {
    ...actual,
    charactersApi: {
      ...actual.charactersApi,
      createCard: (...args: unknown[]) => createCard(...args),
      characterSchema: (...args: unknown[]) => characterSchema(...args),
    },
  }
})

vi.mock('@/features/rulesets/builderHelper', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/features/rulesets/builderHelper')>()
  return {
    ...actual,
    discoverRuleBuilder: (...args: unknown[]) => discoverRuleBuilder(...args),
  }
})

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ success: toastSuccess, error: toastError, warning: vi.fn(), info: vi.fn() }),
}))

import StartingLevelAdvanceHost from '../StartingLevelAdvanceHost.vue'
import CharacterCardEditorModal from '../CharacterCardEditorModal.vue'
import { registerRulesetUi, resetRulesetUiRegistry } from '@/features/rulesets/uiRegistry'
import { useAppLocale } from '@/lib/i18n'

const HostStub = defineComponent({
  name: 'AdvancementWorkbenchHost',
  props: {
    open: { type: Boolean, default: false },
    character: { type: Object, required: true },
    ruleId: { type: String, default: '' },
    language: { type: String, default: '' },
    cardId: { type: String, default: '' },
    targetLevel: { type: Number, default: undefined },
    api: { type: Object, default: undefined },
  },
  emits: ['update:open', 'applied'],
  template: '<div data-testid="advancement-host-stub" />',
})

const BuilderStub = defineComponent({
  name: 'AuthoritativeCharacterBuilder',
  emits: ['submit', 'cancel'],
  template: '<div data-testid="authoritative-builder-stub" />',
})

const ModalStub = defineComponent({
  name: 'DfModal',
  props: { open: { type: Boolean, default: false }, title: { type: String, default: '' } },
  emits: ['close', 'update:open'],
  template: '<div><slot /><slot name="footer" /></div>',
})

async function startFlow(payload: Record<string, unknown>, targetLevel?: number) {
  const wrapper = mount(StartingLevelAdvanceHost, {
    props: { language: 'zh-CN', ruleId: 'dnd2024_srd' },
    global: { stubs: { AdvancementWorkbenchHost: HostStub } },
    attachTo: document.body,
  })
  const started = await (wrapper.vm as unknown as {
    start: (p: Record<string, unknown>, level?: number) => Promise<boolean>
  }).start(payload, targetLevel)
  await flushPromises()
  return { wrapper, started }
}

const payload = {
  name: 'Aria',
  character_name: 'Aria',
  ruleset_character: {
    locale: 'zh-CN',
    build: { level: 1 },
    rule_binding: { rule_id: 'dnd2024_srd' },
  },
}

describe('StartingLevelAdvanceHost', () => {
  beforeEach(() => {
    createCard.mockReset()
    characterSchema.mockReset()
    discoverRuleBuilder.mockReset()
    resetRulesetUiRegistry()
    registerRulesetUi({ ids: ['dnd2024_srd', 'core:dnd2024'], authoritativeBuilder: BuilderStub })
    toastSuccess.mockReset()
    toastError.mockReset()
    useAppLocale().locale.value = 'zh-CN'
  })

  it('creates the card directly when the starting level is 1', async () => {
    createCard.mockResolvedValue({ ok: true, card: { id: 'card-9', rule_id: 'dnd2024_srd' } })
    const { wrapper, started } = await startFlow(payload, 1)
    expect(started).toBe(false)
    expect(createCard).toHaveBeenCalledWith(payload)
    expect(wrapper.findComponent(HostStub).exists()).toBe(false)
    wrapper.unmount()
  })

  it('creates the level-1 card and opens the chain host up to the requested level', async () => {
    createCard.mockResolvedValue({ ok: true, card: { id: 'card-9', rule_id: 'dnd2024_srd' } })
    const { wrapper, started } = await startFlow(payload, 3)
    expect(started).toBe(true)
    expect(createCard).toHaveBeenCalledWith(payload)
    const host = wrapper.findComponent(HostStub)
    expect(host.exists()).toBe(true)
    expect(host.props('cardId')).toBe('card-9')
    expect(host.props('targetLevel')).toBe(3)
    expect(host.props('ruleId')).toBe('dnd2024_srd')
    expect(host.props('character')).toMatchObject({
      id: 'card-9',
      rule_id: 'dnd2024_srd',
      character_name: 'Aria',
      ruleset_character: payload.ruleset_character,
    })

    host.vm.$emit('applied', { level: 3 })
    await flushPromises()
    expect(wrapper.emitted('created')).toHaveLength(1)
    expect(wrapper.findComponent(HostStub).exists()).toBe(false)
    wrapper.unmount()
  })

  it('emits created once when the chain host is closed before reaching the goal', async () => {
    createCard.mockResolvedValue({ ok: true, card: { id: 'card-9', rule_id: 'dnd2024_srd' } })
    const { wrapper } = await startFlow(payload, 4)
    const host = wrapper.findComponent(HostStub)
    host.vm.$emit('update:open', false)
    await flushPromises()
    expect(wrapper.emitted('created')).toHaveLength(1)
    expect(wrapper.findComponent(HostStub).exists()).toBe(false)
    wrapper.unmount()
  })

  it('clamps the goal to the level-20 cap and skips the chain when no card id is returned', async () => {
    createCard.mockResolvedValue({ ok: true, card: { id: 'card-9', rule_id: 'dnd2024_srd' } })
    const capped = await startFlow(payload, 25)
    expect(capped.started).toBe(true)
    expect(capped.wrapper.findComponent(HostStub).props('targetLevel')).toBe(20)
    capped.wrapper.unmount()

    createCard.mockResolvedValue({ ok: true })
    const missing = await startFlow(payload, 3)
    expect(missing.started).toBe(false)
    expect(missing.wrapper.findComponent(HostStub).exists()).toBe(false)
    missing.wrapper.unmount()
  })
})

describe('CharacterCardEditorModal starting level', () => {
  beforeEach(() => {
    createCard.mockReset()
    characterSchema.mockReset()
    discoverRuleBuilder.mockReset()
    toastSuccess.mockReset()
    toastError.mockReset()
    useAppLocale().locale.value = 'zh-CN'
    characterSchema.mockResolvedValue({ rule_attrs: [], rule_attrs_total: null, rule_meta: {} })
    discoverRuleBuilder.mockResolvedValue({
      supported: true,
      quickPresets: [{ id: 'p1', name: 'Fighter', draft: { class_ref: 'class:fighter' } }],
      genericChoices: null,
    })
  })

  function mountModal() {
    return mount(CharacterCardEditorModal, {
      props: {
        card: { character_name: 'Aria', rule_id: 'dnd2024_srd' } as never,
        rules: [{ rule_id: 'dnd2024_srd', name: 'D&D 2024' }] as never,
      },
      global: {
        stubs: {
          DfModal: ModalStub,
          AdvancementWorkbenchHost: HostStub,
          PortraitPickerModal: true,
          CharacterItemsEditor: true,
          VoicePicker: true,
          RoleplayProfileEditor: true,
          CardAuthoritativeSummaryBar: true,
        },
      },
      attachTo: document.body,
    })
  }

  async function submitAuthoritative(wrapper: ReturnType<typeof mountModal>, targetLevel: number) {
    await flushPromises()
    const builder = wrapper.findComponent(BuilderStub)
    expect(builder.exists()).toBe(true)
    builder.vm.$emit('submit', payload, { targetLevel })
    await flushPromises()
  }

  it('opens the advancement chain for a freshly created card when the starting level is above 1', async () => {
    createCard.mockResolvedValue({ ok: true, card: { id: 'card-9', rule_id: 'dnd2024_srd' } })
    const wrapper = mountModal()
    await submitAuthoritative(wrapper, 3)

    expect(createCard).toHaveBeenCalledTimes(1)
    expect(createCard).toHaveBeenCalledWith(payload)
    const host = wrapper.findComponent(HostStub)
    expect(host.exists()).toBe(true)
    expect(host.props('cardId')).toBe('card-9')
    expect(host.props('targetLevel')).toBe(3)
    expect(wrapper.emitted('saved')).toBeUndefined()

    host.vm.$emit('applied', { level: 3 })
    await flushPromises()
    expect(wrapper.emitted('saved')).toHaveLength(1)
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })

  it('finishes directly when the starting level is 1', async () => {
    createCard.mockResolvedValue({ ok: true, card: { id: 'card-9', rule_id: 'dnd2024_srd' } })
    const wrapper = mountModal()
    await submitAuthoritative(wrapper, 1)
    expect(createCard).toHaveBeenCalledTimes(1)
    expect(wrapper.findComponent(HostStub).exists()).toBe(false)
    expect(wrapper.emitted('saved')).toHaveLength(1)
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })

  it('keeps the created card and closes when the chain host is dismissed without finishing', async () => {
    createCard.mockResolvedValue({ ok: true, card: { id: 'card-9', rule_id: 'dnd2024_srd' } })
    const wrapper = mountModal()
    await submitAuthoritative(wrapper, 4)
    const host = wrapper.findComponent(HostStub)
    expect(host.exists()).toBe(true)
    host.vm.$emit('update:open', false)
    await flushPromises()
    expect(wrapper.emitted('saved')).toHaveLength(1)
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })
})

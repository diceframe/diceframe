/* eslint-disable vue/one-component-per-file */
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const characterSchema = vi.hoisted(() => vi.fn())
const updateCardProfile = vi.hoisted(() => vi.fn())
const updateCard = vi.hoisted(() => vi.fn())
const createCard = vi.hoisted(() => vi.fn())
const toastSuccess = vi.hoisted(() => vi.fn())
const toastError = vi.hoisted(() => vi.fn())
const toastConfirm = vi.hoisted(() => vi.fn())

vi.mock('@/api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/endpoints')>()
  return {
    ...actual,
    charactersApi: {
      ...actual.charactersApi,
      characterSchema: (...args: unknown[]) => characterSchema(...args),
      updateCardProfile: (...args: unknown[]) => updateCardProfile(...args),
      updateCard: (...args: unknown[]) => updateCard(...args),
      createCard: (...args: unknown[]) => createCard(...args),
    },
  }
})

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ success: toastSuccess, error: toastError, warning: vi.fn(), info: vi.fn(), confirm: toastConfirm }),
}))

import CharacterCardEditorModal from '../CharacterCardEditorModal.vue'
import { blankPersonaProfile } from '../personaProfile'
import { useAppLocale } from '@/lib/i18n'

const ModalStub = defineComponent({
  name: 'DfModal',
  props: { open: { type: Boolean, default: false }, title: { type: String, default: '' } },
  emits: ['close', 'update:open'],
  template: '<div><slot /><slot name="footer" /></div>',
})

const HostStub = defineComponent({
  name: 'AdvancementWorkbenchHost',
  emits: ['update:open', 'applied'],
  template: '<div />',
})

const stubs = {
  DfModal: ModalStub,
  AuthoritativeCharacterBuilder: true,
  GenericCharacterBuilder: true,
  AdvancementWorkbenchHost: HostStub,
  PortraitPickerModal: true,
  CharacterItemsEditor: true,
  VoicePicker: true,
  RoleplayProfileEditor: true,
  CardAuthoritativeSummaryBar: true,
}

const authoritativeCard = {
  card_id: 'card-1',
  character_name: 'Aria',
  rule_id: 'dnd2024_srd',
  ruleset_character: {
    rule_binding: { rule_id: 'dnd2024_srd' },
    profile: {
      pronouns: 'she/her',
      personality: 'Curious',
      backstory: 'Old storm sailor',
      notes: 'kept privately',
    },
  },
}

const legacyCard = {
  card_id: 'card-2',
  character_name: 'Legacy',
  rule_id: 'dnd2024_srd',
  background: 'Top-level legacy story',
}

function mountModal(card: Record<string, unknown>) {
  return mount(CharacterCardEditorModal, {
    props: {
      card: card as never,
      rules: [{ rule_id: 'dnd2024_srd', name: 'D&D 2024' }] as never,
    },
    global: { stubs },
    attachTo: document.body,
  })
}

async function save(wrapper: ReturnType<typeof mountModal>) {
  const { t } = useAppLocale()
  const button = wrapper.findAll('button').find(b => b.text().trim() === t('saveAction'))
  expect(button).toBeTruthy()
  await button!.trigger('click')
  await flushPromises()
}

describe('CharacterCardEditorModal persona profile', () => {
  beforeEach(() => {
    characterSchema.mockReset()
    updateCardProfile.mockReset()
    updateCard.mockReset()
    createCard.mockReset()
    toastSuccess.mockReset()
    toastError.mockReset()
    toastConfirm.mockReset()
    characterSchema.mockResolvedValue({ rule_attrs: [], rule_attrs_total: null, rule_meta: {} })
    useAppLocale().locale.value = 'zh-CN'
  })

  it('hydrates the seven persona slots from canonical profile and patches them together with the cleared slot', async () => {
    updateCardProfile.mockResolvedValue({ ok: true })
    const wrapper = mountModal(authoritativeCard)
    await flushPromises()
    expect(wrapper.find('[data-testid="persona-profile-editor"]').exists()).toBe(true)
    expect((wrapper.find('[data-testid="persona-profile-input-pronouns"]').element as HTMLTextAreaElement).value).toBe('she/her')
    expect((wrapper.find('[data-testid="persona-profile-input-personality"]').element as HTMLTextAreaElement).value).toBe('Curious')
    expect((wrapper.find('[data-testid="persona-profile-input-backstory"]').element as HTMLTextAreaElement).value).toBe('Old storm sailor')
    expect(wrapper.find('[data-testid="card-editor-background"]').exists()).toBe(false)

    await wrapper.find('[data-testid="persona-profile-input-pronouns"]').setValue('')
    await wrapper.find('[data-testid="persona-profile-input-personality"]').setValue('  Steady  ')
    await save(wrapper)

    expect(updateCardProfile).toHaveBeenCalledTimes(1)
    expect(updateCardProfile.mock.calls[0][0]).toBe('card-1')
    expect(updateCardProfile.mock.calls[0][1]).toEqual({
      character_name: 'Aria',
      portrait: null,
      roleplay_profile: null,
      profile: {
        pronouns: '',
        appearance: '',
        personality: 'Steady',
        backstory: 'Old storm sailor',
        ideals: '',
        bonds: '',
        flaws: '',
      },
    })
    expect(updateCardProfile.mock.calls[0][1]).not.toHaveProperty('background')
    expect(updateCard).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toHaveLength(1)
    expect(wrapper.emitted('close')).toHaveLength(1)
    expect(toastSuccess).toHaveBeenCalled()
    wrapper.unmount()
  })

  it('sends untouched persona values back unchanged so nothing is lost on save', async () => {
    updateCardProfile.mockResolvedValue({ ok: true })
    const wrapper = mountModal(authoritativeCard)
    await flushPromises()
    await save(wrapper)
    expect(updateCardProfile.mock.calls[0][1].profile).toEqual({
      ...blankPersonaProfile(),
      pronouns: 'she/her',
      personality: 'Curious',
      backstory: 'Old storm sailor',
    })
    expect(updateCardProfile.mock.calls[0][1].profile).not.toHaveProperty('notes')
    wrapper.unmount()
  })

  it('keeps the legacy background textarea and saves generic persona for non-authoritative cards', async () => {
    updateCard.mockResolvedValue({ ok: true })
    const legacyCardWithProfile = {
      ...legacyCard,
      profile: { personality: 'Bold', ideals: 'Duty', backstory: 'Ignored legacy story' },
    }
    const wrapper = mountModal(legacyCardWithProfile)
    await flushPromises()
    expect(wrapper.find('[data-testid="persona-profile-editor"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="persona-profile-input-backstory"]').exists()).toBe(false)
    expect((wrapper.find('[data-testid="persona-profile-input-personality"]').element as HTMLTextAreaElement).value).toBe('Bold')
    const background = wrapper.find('[data-testid="card-editor-background"]')
    expect(background.exists()).toBe(true)
    expect((background.element as HTMLTextAreaElement).value).toBe('Top-level legacy story')

    await wrapper.find('[data-testid="persona-profile-input-personality"]').setValue('  Steady  ')
    await save(wrapper)
    expect(updateCard).toHaveBeenCalledTimes(1)
    expect(updateCard.mock.calls[0][0]).toBe('card-2')
    expect(updateCard.mock.calls[0][1].profile).toEqual({
      pronouns: '',
      appearance: '',
      personality: 'Steady',
      ideals: 'Duty',
      bonds: '',
      flaws: '',
    })
    expect(updateCardProfile).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('closes without prompting when the draft matches the loaded baseline', async () => {
    const wrapper = mountModal(authoritativeCard)
    await flushPromises()
    const cancelButton = wrapper.findAll('button').find(b => b.text().trim() === useAppLocale().t('cancel'))
    expect(cancelButton).toBeTruthy()
    await cancelButton!.trigger('click')
    await flushPromises()
    expect(toastConfirm).not.toHaveBeenCalled()
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })

  it('confirms before closing when the draft has unsaved edits', async () => {
    toastConfirm.mockResolvedValueOnce(false).mockResolvedValueOnce(true)
    const wrapper = mountModal(authoritativeCard)
    await flushPromises()
    await wrapper.find('[data-testid="persona-profile-input-personality"]').setValue('Changed')
    const cancelButton = wrapper.findAll('button').find(b => b.text().trim() === useAppLocale().t('cancel'))
    expect(cancelButton).toBeTruthy()

    await cancelButton!.trigger('click')
    await flushPromises()
    expect(toastConfirm).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('close')).toBeUndefined()

    await cancelButton!.trigger('click')
    await flushPromises()
    expect(toastConfirm).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })
})

import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import PersonaProfileEditor from '../PersonaProfileEditor.vue'
import {
  PERSONA_SLOTS,
  PERSONA_TOTAL_LIMIT,
  blankPersonaProfile,
  personaProfileOf,
  personaProfilePayload,
} from '../personaProfile'
import { useAppLocale } from '@/lib/i18n'

function mountEditor(initial = blankPersonaProfile()) {
  const wrapper = mount(PersonaProfileEditor, {
    props: {
      modelValue: initial,
      'onUpdate:modelValue': (value: typeof initial) => {
        wrapper.setProps({ modelValue: value })
      },
    },
  })
  return wrapper
}

describe('personaProfile helpers', () => {
  it('reads only the seven persona slots from the canonical profile', () => {
    const fields = personaProfileOf({
      ruleset_character: {
        profile: {
          pronouns: 'she/her',
          personality: 'Curious',
          backstory: 'Raised by librarians',
          notes: 'secret notes',
          ideals: 42,
        },
      },
    })
    expect(fields).toEqual({
      ...blankPersonaProfile(),
      pronouns: 'she/her',
      personality: 'Curious',
      backstory: 'Raised by librarians',
    })
    expect(personaProfileOf(null)).toEqual(blankPersonaProfile())
    expect(personaProfileOf({ ruleset_character: { profile: 'not-an-object' } })).toEqual(blankPersonaProfile())
    expect(personaProfileOf({
      profile: { personality: 'Bold', notes: 'secret', ideals: 'Duty' },
    })).toEqual({ ...blankPersonaProfile(), personality: 'Bold', ideals: 'Duty' })
    expect(personaProfileOf({
      character_sheet: { profile: { bonds: 'Her sister' } },
    })).toEqual({ ...blankPersonaProfile(), bonds: 'Her sister' })
  })

  it('builds a full PATCH payload with trimmed values so cleared slots remove keys', () => {
    const payload = personaProfilePayload({
      ...blankPersonaProfile(),
      pronouns: '  he/him ',
      backstory: '  Storm sailor  ',
      flaws: '',
    })
    expect(payload).toEqual({
      pronouns: 'he/him',
      appearance: '',
      personality: '',
      backstory: 'Storm sailor',
      ideals: '',
      bonds: '',
      flaws: '',
    })
    expect(Object.keys(payload)).toHaveLength(PERSONA_SLOTS.length)
    expect(payload).not.toHaveProperty('notes')

    const generic = personaProfilePayload(
      { ...blankPersonaProfile(), personality: ' Steady ', backstory: 'Kept elsewhere' },
      { includeBackstory: false },
    )
    expect(generic).not.toHaveProperty('backstory')
    expect(generic.personality).toBe('Steady')
  })
})

describe('PersonaProfileEditor', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders the seven persona slots with counters and limits', () => {
    const { t } = useAppLocale()
    const wrapper = mountEditor({ ...blankPersonaProfile(), personality: 'Curious' })
    expect(wrapper.find('[data-testid="persona-profile-editor"]').text()).toContain(t('characterPersonaTitle'))
    expect(wrapper.find('[data-testid="persona-profile-editor"]').text()).toContain(t('characterPersonaHint'))
    expect(wrapper.findAll('[data-testid^="persona-profile-input-"]')).toHaveLength(PERSONA_SLOTS.length)
    expect(wrapper.find('[data-testid="persona-profile-counter-personality"]').text()).toContain('7 / 120')
    expect(wrapper.find('[data-testid="persona-profile-total"]').text()).toContain(`7 / ${PERSONA_TOTAL_LIMIT}`)
    expect(wrapper.find('[data-testid="persona-profile-input-backstory"]').attributes('maxlength')).toBeUndefined()
    expect(wrapper.find('[data-testid="persona-profile-total-over"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('emits a new profile object on input without dropping other slots', async () => {
    const wrapper = mountEditor({ ...blankPersonaProfile(), pronouns: 'they/them' })
    await wrapper.find('[data-testid="persona-profile-input-personality"]').setValue('Steady')
    const emitted = wrapper.emitted('update:modelValue')!
    expect(emitted[emitted.length - 1]).toEqual([{ ...blankPersonaProfile(), pronouns: 'they/them', personality: 'Steady' }])
    expect(wrapper.find('[data-testid="persona-profile-counter-personality"]').text()).toContain('6 / 120')
    wrapper.unmount()
  })

  it('allows a field to exceed its GM summary cap because the card still saves it', async () => {
    const wrapper = mountEditor()
    const long = 'x'.repeat(125)
    await wrapper.find('[data-testid="persona-profile-input-personality"]').setValue(long)
    const emitted = wrapper.emitted('update:modelValue')!
    expect(emitted[emitted.length - 1]).toEqual([{ ...blankPersonaProfile(), personality: long }])
    expect(wrapper.find('[data-testid="persona-profile-counter-personality"]').text()).toContain('125 / 120')
    wrapper.unmount()
  })

  it('hides the backstory slot when the long background textarea owns it', () => {
    const wrapper = mount(PersonaProfileEditor, {
      props: {
        modelValue: { ...blankPersonaProfile(), backstory: 'hidden', personality: 'Curious' },
        hideBackstory: true,
      },
    })
    expect(wrapper.findAll('[data-testid^="persona-profile-input-"]')).toHaveLength(PERSONA_SLOTS.length - 1)
    expect(wrapper.find('[data-testid="persona-profile-input-backstory"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="persona-profile-total"]').text()).toContain(`7 / ${PERSONA_TOTAL_LIMIT}`)
    wrapper.unmount()
  })

  it('warns when the total exceeds the GM excerpt cap without blocking input', async () => {
    const { t } = useAppLocale()
    const wrapper = mountEditor({ ...blankPersonaProfile(), backstory: 'x'.repeat(150), appearance: 'y'.repeat(100), personality: 'z'.repeat(120), ideals: 'i'.repeat(60) })
    expect(wrapper.find('[data-testid="persona-profile-total-over"]').text()).toBe(
      t('workbenchPersona.totalOverLimit', { limit: PERSONA_TOTAL_LIMIT }),
    )
    await wrapper.find('[data-testid="persona-profile-input-bonds"]').setValue('known')
    expect(wrapper.find('[data-testid="persona-profile-total-over"]').exists()).toBe(true)
    wrapper.unmount()
  })
})

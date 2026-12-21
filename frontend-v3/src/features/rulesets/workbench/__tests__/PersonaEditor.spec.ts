import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import PersonaEditor from '../components/PersonaEditor.vue'
import { useAppLocale } from '@/lib/i18n'
import { formatWorkbenchIssue } from '../errors'
import { harness, type HarnessOptions } from './helpers'
import { personaRequirement, personaWarningIssue } from './fixtures'
import type { Requirement } from '../types.gen'

async function mountPersona(requirement: Requirement = personaRequirement(), over: HarnessOptions = {}) {
  const h = harness({ planRequirements: [requirement], ...over })
  await h.store.open()
  const wrapper = mount(PersonaEditor, {
    props: { workbench: h.store, requirement },
    attachTo: document.body,
  })
  return { h, wrapper }
}

describe('PersonaEditor', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders slots, labels and limits from the requirement instead of a fixed list', async () => {
    const { t } = useAppLocale()
    const custom: Requirement = {
      id: 'persona',
      kind: 'persona',
      title: 'Persona',
      required: false,
      default_layer: 'guided',
      persona: {
        slots: [
          { key: 'bonds', label: 'Custom Bonds', limit: 5, required: true },
          { key: 'flaws', label: 'Custom Flaws', limit: 7 },
        ],
      },
    }
    const { wrapper } = await mountPersona(custom)
    expect(wrapper.find('[data-testid="persona-input-bonds"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="persona-input-flaws"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="persona-input-ideals"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Custom Bonds')
    expect(wrapper.text()).toContain('Custom Flaws')
    expect(wrapper.find('[data-testid="persona-counter-bonds"]').text()).toBe(
      t('workbenchPersona.counter', { count: 0, limit: 5 }),
    )
    expect(wrapper.findAll('[data-testid="persona-slot-required"]')).toHaveLength(1)
    expect(wrapper.find('[data-testid="persona-total"]').exists()).toBe(false)
    wrapper.unmount()

    const empty = await mountPersona({
      id: 'persona',
      kind: 'persona',
      title: 'Persona',
      persona: { slots: [] },
    })
    expect(empty.wrapper.find('[data-testid="persona-editor"]').exists()).toBe(true)
    expect(empty.wrapper.findAll('[data-testid^="persona-input-"]')).toHaveLength(0)
    empty.wrapper.unmount()
  })

  it('writes persona fields through the store and updates the counter', async () => {
    const { t } = useAppLocale()
    const { h, wrapper } = await mountPersona()
    await wrapper.find('[data-testid="persona-input-personality"]').setValue('Curious')
    expect(h.store.draft.value.persona).toEqual({ personality: 'Curious' })
    expect(wrapper.find('[data-testid="persona-counter-personality"]').text()).toBe(
      t('workbenchPersona.counter', { count: 7, limit: 10 }),
    )
    expect(wrapper.find('[data-testid="persona-over-personality"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('warns when a slot exceeds its limit', async () => {
    const { t } = useAppLocale()
    const { h, wrapper } = await mountPersona()
    await wrapper.find('[data-testid="persona-input-personality"]').setValue('More than ten chars')
    expect(h.store.draft.value.persona).toEqual({ personality: 'More than ten chars' })
    expect(wrapper.find('[data-testid="persona-over-personality"]').text()).toBe(
      t('workbenchPersona.overLimit', { limit: 10 }),
    )
    wrapper.unmount()
  })

  it('renders suggestion chips per slot and writes the clicked suggestion', async () => {
    const { h, wrapper } = await mountPersona()
    expect(wrapper.find('[data-testid="persona-chip-personality-0"]').text()).toBe('Curious')
    expect(wrapper.find('[data-testid="persona-chip-personality-1"]').exists()).toBe(false)
    expect(wrapper.findAll('[data-testid^="persona-chip-ideals-"]')).toHaveLength(2)
    await wrapper.find('[data-testid="persona-chip-ideals-1"]').trigger('click')
    expect(h.store.draft.value.persona).toEqual({ ideals: 'Power' })
    wrapper.unmount()
  })

  it('tracks the total limit across slots and flags overspend', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountPersona()
    await wrapper.find('[data-testid="persona-input-personality"]').setValue('0123456789')
    expect(wrapper.find('[data-testid="persona-total"]').text()).toBe(
      t('workbenchPersona.counter', { count: 10, limit: 16 }),
    )
    expect(wrapper.find('[data-testid="persona-total-over"]').exists()).toBe(false)

    await wrapper.find('[data-testid="persona-input-ideals"]').setValue('0123456789')
    expect(wrapper.find('[data-testid="persona-total"]').text()).toBe(
      t('workbenchPersona.counter', { count: 20, limit: 16 }),
    )
    expect(wrapper.find('[data-testid="persona-total-over"]').text()).toBe(
      t('workbenchPersona.totalOverLimit', { limit: 16 }),
    )
    wrapper.unmount()
  })

  it('shows server warnings without error styling and hints that persona is optional', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountPersona(personaRequirement(), {
      evalOver: { issues: [personaWarningIssue] },
    })
    const warning = wrapper.find('[data-testid="persona-warning-personality"]')
    expect(warning.text()).toBe(formatWorkbenchIssue(t, personaWarningIssue))
    expect(warning.classes().join(' ')).not.toContain('danger')
    expect(wrapper.find('[data-testid="persona-optional-hint"]').text()).toBe(
      t('workbenchPersona.optionalHint'),
    )
    wrapper.unmount()

    const required = await mountPersona({ ...personaRequirement(), required: true })
    expect(required.wrapper.find('[data-testid="persona-optional-hint"]').exists()).toBe(false)
    required.wrapper.unmount()
  })
})

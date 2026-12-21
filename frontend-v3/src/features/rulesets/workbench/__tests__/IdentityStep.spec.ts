import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import IdentityStep from '../components/IdentityStep.vue'
import { useAppLocale } from '@/lib/i18n'
import { harness } from './helpers'
import { identityChoices } from './fixtures'
import type { BuilderChoices, BuilderChoicesStatus } from '../choices'

interface IdentityProps {
  choices?: BuilderChoices | null
  status?: BuilderChoicesStatus
  errorMessage?: string | null
}

async function mountIdentity(over: IdentityProps = {}) {
  const h = harness({ planRequirements: [] })
  await h.store.open()
  const wrapper = mount(IdentityStep, {
    props: {
      workbench: h.store,
      choices: over.choices === undefined ? identityChoices() : over.choices,
      status: over.status ?? 'ready',
      errorMessage: over.errorMessage ?? null,
    },
    attachTo: document.body,
  })
  return { h, wrapper }
}

describe('IdentityStep', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders species, class and background pickers from the choices payload', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountIdentity()
    const species = wrapper.find('[data-testid="identity-species"]')
    const targetClass = wrapper.find('[data-testid="identity-class"]')
    const background = wrapper.find('[data-testid="identity-background"]')
    expect(species.findAll('[data-testid^="option-"]').length).toBeGreaterThanOrEqual(2)
    expect(species.find('[data-testid="option-species:elf"]').exists()).toBe(true)
    expect(species.find('[data-testid="option-species:dwarf"]').exists()).toBe(true)
    expect(targetClass.find('[data-testid="option-class:mage"]').exists()).toBe(true)
    expect(targetClass.find('[data-testid="option-class:fighter"]').exists()).toBe(true)
    expect(background.find('[data-testid="option-background:scholar"]').exists()).toBe(true)
    expect(wrapper.text()).toContain(t('workbenchWorkspace.identityTitle'))
    expect(species.text()).toContain(t('workbenchWorkspace.species'))
    expect(targetClass.text()).toContain(t('workbenchWorkspace.class'))
    expect(background.text()).toContain(t('workbenchWorkspace.background'))
    wrapper.unmount()
  })

  it('writes the picked species to species_ref', async () => {
    const { h, wrapper } = await mountIdentity()
    await wrapper.find('[data-testid="option-species:elf"]').trigger('click')
    expect(h.store.draft.value.species_ref).toBe('species:elf')
    wrapper.unmount()
  })

  it('writes the picked class to class_ref and triggers a fresh plan request', async () => {
    const { h, wrapper } = await mountIdentity()
    expect(h.planCalls).toHaveLength(1)
    await wrapper.find('[data-testid="option-class:mage"]').trigger('click')
    expect(h.store.draft.value.class_ref).toBe('class:mage')
    await h.store.flushScheduled()
    expect(h.planCalls).toHaveLength(2)
    expect((h.planCalls[1]!.draft as Record<string, unknown>).class_ref).toBe('class:mage')
    wrapper.unmount()
  })

  it('writes the picked background to background_ref', async () => {
    const { h, wrapper } = await mountIdentity()
    await wrapper.find('[data-testid="option-background:scholar"]').trigger('click')
    expect(h.store.draft.value.background_ref).toBe('background:scholar')
    wrapper.unmount()
  })

  it('shows loading, error and retry states and the no-results notice when choices are empty', async () => {
    const { t } = useAppLocale()
    const loading = await mountIdentity({ choices: null, status: 'loading' })
    expect(loading.wrapper.find('[data-testid="identity-loading"]').text()).toBe(
      t('workbenchWorkspace.loadingChoices'),
    )
    expect(loading.wrapper.find('[data-testid="option-picker"]').exists()).toBe(false)
    loading.wrapper.unmount()

    const idle = await mountIdentity({ choices: null, status: 'idle' })
    expect(idle.wrapper.find('[data-testid="identity-loading"]').exists()).toBe(true)
    idle.wrapper.unmount()

    const errored = await mountIdentity({ choices: null, status: 'error', errorMessage: 'Choices unavailable' })
    expect(errored.wrapper.find('[data-testid="identity-error"]').text()).toBe('Choices unavailable')
    await errored.wrapper.find('[data-testid="identity-retry"]').trigger('click')
    expect(errored.wrapper.emitted('retry')).toHaveLength(1)
    errored.wrapper.unmount()

    const defaultError = await mountIdentity({ choices: null, status: 'error', errorMessage: null })
    expect(defaultError.wrapper.find('[data-testid="identity-error"]').text()).toBe(
      t('workbenchWorkspace.choicesError'),
    )
    defaultError.wrapper.unmount()

    const readyEmpty = await mountIdentity({
      choices: { classes: [], species: [], backgrounds: [] },
      status: 'ready',
    })
    expect(readyEmpty.wrapper.find('[data-testid="option-no-results"]').exists()).toBe(true)
    readyEmpty.wrapper.unmount()
  })
})

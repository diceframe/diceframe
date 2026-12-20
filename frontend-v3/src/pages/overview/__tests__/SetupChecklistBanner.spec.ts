import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import SetupChecklistBanner from '../SetupChecklistBanner.vue'

describe('SetupChecklistBanner', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('renders error recovery banner with retry CTA when settingsError is present', async () => {
    const wrapper = mount(SetupChecklistBanner, {
      global: { plugins: [i18n] },
      props: {
        settingsLoaded: false,
        settingsLoading: false,
        settingsError: 'Network offline',
        hasConfiguredProvider: false,
        hasGames: false,
      },
    })

    expect(wrapper.find('[data-testid="setup-checklist-error"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Network offline')
    await wrapper.find('[data-testid="setup-checklist-retry"]').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
  })

  it('renders guided onboarding checklist when AI is configured and 0 saves exist', async () => {
    const wrapper = mount(SetupChecklistBanner, {
      global: { plugins: [i18n] },
      props: {
        settingsLoaded: true,
        settingsLoading: false,
        settingsError: '',
        hasConfiguredProvider: true,
        hasGames: false,
      },
    })

    expect(wrapper.find('[data-testid="setup-checklist-banner"]').exists()).toBe(true)
    await wrapper.find('[data-testid="setup-checklist-create"]').trigger('click')
    await wrapper.find('[data-testid="setup-checklist-join"]').trigger('click')
    expect(wrapper.emitted('create')).toHaveLength(1)
    expect(wrapper.emitted('join')).toHaveLength(1)
  })

  it('hides checklist when saves already exist or provider is unconfigured', () => {
    const withGames = mount(SetupChecklistBanner, {
      global: { plugins: [i18n] },
      props: {
        settingsLoaded: true,
        settingsLoading: false,
        settingsError: '',
        hasConfiguredProvider: true,
        hasGames: true,
      },
    })
    expect(withGames.find('[data-testid="setup-checklist-banner"]').exists()).toBe(false)

    const unconfigured = mount(SetupChecklistBanner, {
      global: { plugins: [i18n] },
      props: {
        settingsLoaded: true,
        settingsLoading: false,
        settingsError: '',
        hasConfiguredProvider: false,
        hasGames: false,
      },
    })
    expect(unconfigured.find('[data-testid="setup-checklist-banner"]').exists()).toBe(false)
  })
})

import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import DossierProfileTab from '../dossier/DossierProfileTab.vue'
import { useAppLocale } from '@/lib/i18n'
import type { FullDossierProfile } from '../fullDossierModel'

function profile(over: Partial<FullDossierProfile> = {}): FullDossierProfile {
  return {
    pronouns: '',
    appearance: '',
    personality: '',
    backstory: '',
    ideals: '',
    bonds: '',
    flaws: '',
    notes: '',
    voiceProfile: '',
    roleplaySpeechStyles: [],
    roleplayCatchphrase: '',
    roleplaySocialTendency: '',
    roleplaySampleLines: '',
    ...over,
  }
}

function mountTab(value: FullDossierProfile) {
  return mount(DossierProfileTab, {
    props: { profile: value },
    attachTo: document.body,
  })
}

describe('DossierProfileTab', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders the current roleplay_profile fields', () => {
    const wrapper = mountTab(profile({
      roleplaySpeechStyles: ['calm_terse', 'warm_polite'],
      roleplayCatchphrase: 'Stay sharp.',
      roleplaySocialTendency: 'Watches before speaking.',
      roleplaySampleLines: '"Hold the line."',
    }))
    const block = wrapper.find('[data-testid="dossier-roleplay-profile"]')
    expect(block.exists()).toBe(true)
    const { t } = useAppLocale()
    const styles = wrapper.find('[data-testid="dossier-rp-speech-styles"]')
    expect(styles.text()).toContain(t('roleplayStyleCalmTerse'))
    expect(styles.text()).toContain(t('roleplayStyleWarmPolite'))
    expect(styles.text()).not.toContain('calm_terse')
    expect(wrapper.find('[data-testid="dossier-rp-catchphrase"]').text()).toContain('Stay sharp.')
    expect(wrapper.find('[data-testid="dossier-rp-social-tendency"]').text()).toContain('Watches before speaking.')
    expect(wrapper.find('[data-testid="dossier-rp-sample-lines"]').text()).toContain('"Hold the line."')
    wrapper.unmount()
  })

  it('keeps unknown custom speech style tags verbatim', () => {
    const wrapper = mountTab(profile({ roleplaySpeechStyles: ['deadpan_dry'] }))
    expect(wrapper.find('[data-testid="dossier-rp-speech-styles"]').text()).toContain('deadpan_dry')
    wrapper.unmount()
  })

  it('shows only the roleplay fields that have values', () => {
    const wrapper = mountTab(profile({ roleplayCatchphrase: 'Onward.' }))
    expect(wrapper.find('[data-testid="dossier-roleplay-profile"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="dossier-rp-catchphrase"]').text()).toContain('Onward.')
    expect(wrapper.find('[data-testid="dossier-rp-speech-styles"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="dossier-rp-sample-lines"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows the empty hint when no profile field is filled', () => {
    const wrapper = mountTab(profile())
    expect(wrapper.find('[data-testid="dossier-roleplay-profile"]').exists()).toBe(false)
    expect(wrapper.text()).toContain(useAppLocale().t('dossierProfileEmpty'))
    wrapper.unmount()
  })
})

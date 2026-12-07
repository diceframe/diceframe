import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it } from 'vitest'
import { i18n } from '../src/i18n'
import SetupChecklist from '../src/features/onboarding/SetupChecklist.vue'
import type { AppConfig } from '../src/api/types'

const routes = [
  { name: 'settings', path: '/settings', component: { template: '<div />' } },
  { name: 'create', path: '/create', component: { template: '<div />' } },
]

const emptyConfig: AppConfig = { ai_providers: [], llm_provider_ref: '', model: '' }
const providerOnly: AppConfig = {
  ai_providers: [{ id: 'main', name: 'Local', base_url: 'http://localhost:8000/v1', api_format: 'openai' }],
  llm_provider_ref: '',
  model: '',
}
const readyConfig: AppConfig = { ...providerOnly, llm_provider_ref: 'main', model: 'gpt-test' }

function mountChecklist(props: Record<string, unknown> = {}) {
  return mount(SetupChecklist, {
    props: { config: emptyConfig, ...props },
    global: { plugins: [i18n, createRouter({ history: createMemoryHistory(), routes })] },
  })
}

describe('SetupChecklist', () => {
  beforeEach(() => {
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
  })

  it('walks a fresh install through provider, model and first game in order', () => {
    const wrapper = mountChecklist({ config: emptyConfig })
    expect(wrapper.get('[data-testid="setup-step-provider"]').classes()).toContain('is-current')
    expect(wrapper.get('[data-testid="setup-step-model"]').classes()).toContain('is-todo')
    expect(wrapper.get('[data-testid="setup-step-game"]').classes()).toContain('is-todo')
    expect(wrapper.text()).toContain('已完成 0/3')

    expect(wrapper.get('[data-testid="setup-action-provider"]').attributes('href')).toContain('/settings?section=api')
    expect(wrapper.get('[data-testid="setup-action-model"]').attributes('href')).toContain('/settings?section=models')
    expect(wrapper.get('[data-testid="setup-action-game"]').attributes('href')).toContain('/create')
  })

  it('does not treat a saved provider as a usable model', () => {
    const wrapper = mountChecklist({ config: providerOnly })
    expect(wrapper.get('[data-testid="setup-step-provider"]').classes()).toContain('is-done')
    expect(wrapper.get('[data-testid="setup-step-model"]').classes()).toContain('is-current')
    expect(wrapper.find('[data-testid="setup-action-provider"]').exists()).toBe(false)
  })

  it('removes the checklist once the main model is configured', () => {
    const configured = mountChecklist({ config: readyConfig, hasGames: false, hideWhenReady: true })
    expect(configured.find('[data-testid="setup-checklist"]').exists()).toBe(false)

    // Still incomplete, so the guide stays and points at the next step.
    const pending = mountChecklist({ config: providerOnly, hideWhenReady: true })
    expect(pending.find('[data-testid="setup-checklist"]').exists()).toBe(true)
    expect(pending.get('[data-testid="setup-step-model"]').classes()).toContain('is-current')
  })

  it('keeps the checklist on screen when the config read failed', () => {
    const wrapper = mountChecklist({ config: null, error: 'offline', hideWhenReady: true })
    expect(wrapper.find('[data-testid="setup-checklist"]').exists()).toBe(true)
  })

  it('waits while the configuration is unknown instead of counting it as nothing done', () => {
    expect(mountChecklist({ config: null, loading: true }).find('[data-testid="setup-checklist"]').exists()).toBe(false)
    // A failed read is a known state: its error and retry stay reachable.
    expect(mountChecklist({ config: null, loading: true, error: 'offline' }).find('[role="alert"]').exists()).toBe(true)
  })

  it('offers invited players the join entry instead of the steps, on a fresh install only', async () => {
    const fresh = mountChecklist({ config: emptyConfig, hasGames: false })
    expect(fresh.get('[data-testid="setup-guest"]').text()).toContain('只想加入好友的对局')
    // The entry is spelled like the overview page's own button, not copied by hand.
    expect(fresh.get('[data-testid="setup-join"]').text()).toBe('加入好友')
    await fresh.get('[data-testid="setup-join"]').trigger('click')
    expect(fresh.emitted('join')).toHaveLength(1)

    // Returning players, and the settings page scope, are not first-run players.
    expect(mountChecklist({ config: emptyConfig, hasGames: true }).find('[data-testid="setup-guest"]').exists()).toBe(false)
    expect(mountChecklist({ config: emptyConfig, scope: 'models' }).find('[data-testid="setup-guest"]').exists()).toBe(false)
  })

  it('keeps step three open when a model is ready but no save exists', () => {
    const wrapper = mountChecklist({ config: readyConfig, hasGames: false })
    expect(wrapper.get('[data-testid="setup-step-game"]').classes()).toContain('is-current')
    expect(wrapper.text()).toContain('已完成 2/3')
  })

  it('drops the first-game step on the settings page and hides when that part is done', () => {
    const settingsSteps = mountChecklist({ config: emptyConfig, scope: 'models' })
    expect(settingsSteps.find('[data-testid="setup-step-game"]').exists()).toBe(false)
    expect(settingsSteps.text()).toContain('已完成 0/2')

    const configured = mountChecklist({ config: readyConfig, scope: 'models', hideWhenReady: true })
    expect(configured.find('[data-testid="setup-checklist"]').exists()).toBe(false)
  })

  it('remembers a collapsed checklist and reopens it', async () => {
    const wrapper = mountChecklist({ config: emptyConfig })
    await wrapper.get('[data-testid="setup-toggle"]').trigger('click')
    expect(wrapper.get('[data-testid="setup-toggle"]').attributes('aria-expanded')).toBe('false')
    expect(localStorage.getItem('diceframe:onboarding:setup:v1')).toBe('closed')
    wrapper.unmount()

    const remounted = mountChecklist({ config: emptyConfig })
    expect(remounted.get('[data-testid="setup-toggle"]').attributes('aria-expanded')).toBe('false')
  })

  it('keeps a config read failure visible with a retry emit', async () => {
    const wrapper = mountChecklist({ config: null, error: 'offline' })
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
    await wrapper.get('[data-testid="setup-retry"]').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
  })
})
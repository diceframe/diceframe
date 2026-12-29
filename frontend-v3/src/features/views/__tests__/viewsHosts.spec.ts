import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const moduleViews = vi.hoisted(() => vi.fn())
const gameViews = vi.hoisted(() => vi.fn())
const submitIntent = vi.hoisted(() => vi.fn())

vi.mock('../api', () => ({
  viewsApi: { moduleViews, gameViews },
}))

vi.mock('@/features/rulesets/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/features/rulesets/api')>()
  return {
    ...actual,
    rulesetsApi: { ...actual.rulesetsApi, submitIntent },
  }
})

import ModuleViewsSection from '../ModuleViewsSection.vue'
import GameSurfaceHost from '../game/GameSurfaceHost.vue'
import { clearGameViewsCache } from '../game/useGameViews'
import ViewSurface from '../ViewSurface.vue'
import { surfaceComponent } from '../surfaceRegistry'

function projection(overrides: Record<string, unknown> = {}) {
  return {
    surface: 'compendium_entry',
    view_id: 'demo.relic_entry',
    target: { kind: 'pack:demo:relic' },
    root: {
      component: 'card',
      title: 'Relic',
      children: [
        { component: 'text', text: 'Sun Relic' },
        {
          component: 'button',
          label: 'Activate',
          action: { type: 'mechanics.action', action: 'module:demo:demo-mechanics.activate', params: { n: 1 } },
        },
      ],
    },
    diagnostics: [],
    ...overrides,
  }
}

describe('views hosts', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    clearGameViewsCache()
    moduleViews.mockReset()
    gameViews.mockReset()
    submitIntent.mockReset()
  })

  it('module views section renders declared surfaces and hides when empty', async () => {
    moduleViews.mockResolvedValueOnce({ ok: true, surfaces: [projection()] })
    const wrapper = mount(ModuleViewsSection, {
      props: { moduleId: 'demo' },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    expect(moduleViews).toHaveBeenCalledWith('demo', expect.objectContaining({ language: expect.any(String) }))
    expect(wrapper.find('[data-testid="module-views-section"]').exists()).toBe(true)
    expect(wrapper.find('[data-surface="compendium_entry"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Sun Relic')
    await wrapper.find('button').trigger('click')
    expect(useToastStore().items.some(item => item.text === i18n.global.t('views.previewActionHint'))).toBe(true)

    moduleViews.mockResolvedValueOnce({ ok: true, surfaces: [] })
    const empty = mount(ModuleViewsSection, {
      props: { moduleId: 'empty' },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    expect(empty.find('[data-testid="module-views-section"]').exists()).toBe(false)
  })

  it('game surface host submits mechanics actions through the formal intent route', async () => {
    gameViews.mockResolvedValue({ ok: true, surfaces: [projection()] })
    submitIntent.mockResolvedValue({ ok: true })
    const wrapper = mount(GameSurfaceHost, {
      props: { gameKey: 'g1', surface: 'compendium_entry' },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    expect(gameViews).toHaveBeenCalledWith('g1', expect.objectContaining({ language: expect.any(String) }))
    await wrapper.find('button').trigger('click')
    await flushPromises()
    expect(submitIntent).toHaveBeenCalledTimes(1)
    const [key, intent] = submitIntent.mock.calls[0]
    expect(key).toBe('g1')
    expect(intent).toMatchObject({
      type: 'mechanics.action',
      action: 'module:demo:demo-mechanics.activate',
      params: { n: 1 },
    })
    expect(typeof intent.action_id).toBe('string')
    expect(gameViews).toHaveBeenCalledTimes(2)
  })

  it('game surface host maps intent bindings and swallows failed projections', async () => {
    gameViews.mockResolvedValueOnce({
      ok: true,
      surfaces: [projection({
        surface: 'action_bar',
        root: {
          component: 'button',
          label: 'Strike',
          action: { type: 'intent', name: 'attack', arguments: { target: 'goblin' } },
        },
      })],
    })
    submitIntent.mockResolvedValue({ ok: false, error: 'denied' })
    const wrapper = mount(GameSurfaceHost, {
      props: { gameKey: 'g2', surface: 'action_bar' },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    await wrapper.find('button').trigger('click')
    await flushPromises()
    expect(submitIntent.mock.calls[0][1]).toMatchObject({ type: 'attack', target: 'goblin' })
    expect(useToastStore().items.some(item => item.kind === 'error')).toBe(true)

    gameViews.mockRejectedValueOnce(new Error('offline'))
    const offline = mount(GameSurfaceHost, {
      props: { gameKey: 'g3', surface: 'ledger_card' },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    expect(offline.text()).toBe('')
  })
})

describe('views hosts hardening', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    clearGameViewsCache()
    moduleViews.mockReset()
    gameViews.mockReset()
    submitIntent.mockReset()
  })

  it('strips reserved intent envelope keys and puts type last', async () => {
    gameViews.mockResolvedValue({
      ok: true,
      surfaces: [projection({
        surface: 'action_bar',
        root: {
          component: 'button',
          label: 'Inspect',
          action: {
            type: 'intent',
            name: 'inspect',
            arguments: { type: 'adventure.node.complete', target: 'x', preview: true, entropy: 1 },
          },
        },
      })],
    })
    submitIntent.mockResolvedValue({ ok: true })
    const wrapper = mount(GameSurfaceHost, {
      props: { gameKey: 'g4', surface: 'action_bar' },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    await wrapper.find('button').trigger('click')
    await flushPromises()
    const intent = submitIntent.mock.calls[0][1]
    expect(intent).toEqual({ target: 'x', type: 'inspect' })
    expect(Object.keys(intent).at(-1)).toBe('type')
  })

  it('bumps the shared revision after submit so sibling hosts coalesce into one refresh', async () => {
    gameViews.mockResolvedValue({
      ok: true,
      surfaces: [
        projection({
          surface: 'action_bar',
          view_id: 'demo.actions',
          root: {
            component: 'button',
            label: 'Activate',
            action: { type: 'intent', name: 'inspect', arguments: {} },
          },
        }),
        projection({
          surface: 'ledger_card',
          view_id: 'demo.ledger',
          root: { component: 'text', text: 'Ledger Ready' },
        }),
      ],
    })
    submitIntent.mockResolvedValue({ ok: true })
    const actionHost = mount(GameSurfaceHost, {
      props: { gameKey: 'shared-room', surface: 'action_bar' },
      global: { plugins: [i18n] },
    })
    const ledgerHost = mount(GameSurfaceHost, {
      props: { gameKey: 'shared-room', surface: 'ledger_card' },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    expect(gameViews).toHaveBeenCalledTimes(1)
    gameViews.mockClear()
    await actionHost.find('button').trigger('click')
    await flushPromises()
    expect(gameViews).toHaveBeenCalledTimes(1)
    expect(gameViews).toHaveBeenCalledWith('shared-room', expect.objectContaining({ language: expect.any(String) }))
    expect(ledgerHost.text()).toContain('Ledger Ready')
  })

  it('prototype-named surfaces fall back to the generic renderer', () => {
    expect(surfaceComponent('toString')).toBe(ViewSurface)
    expect(surfaceComponent('__proto__')).toBe(ViewSurface)
    expect(surfaceComponent('item_card')).not.toBe(ViewSurface)
  })
})

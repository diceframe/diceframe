import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { UiPreferencesPayload } from '@/api/modules/system'
import { resetUiPreferencesForTest, syncUiPreferencesFromServer } from '@/composables/useUiPreferences'
import ContextualGuide from '../ContextualGuide.vue'
import { resetGuidedTourForTest, useGuidedTour } from '../useGuidedTour'

const updateMock = vi.fn()
type PreferencesResponse = { ok: true; preferences: UiPreferencesPayload }

describe('ContextualGuide', () => {
  beforeEach(() => {
    updateMock.mockReset().mockImplementation(async (patch: Record<string, unknown>) => ({
      ok: true,
      preferences: patch,
    }))
    resetUiPreferencesForTest({
      get: vi.fn().mockResolvedValue({ ok: true, preferences: { completed_tours: [] } }),
      update: updateMock,
    })
  })

  afterEach(() => {
    resetGuidedTourForTest()
    localStorage.removeItem('diceframe:guide:spec-guide')
    localStorage.removeItem('diceframe:guide:auto-guide')
    localStorage.removeItem('diceframe:guide:server-done')
    localStorage.removeItem('diceframe:guide:old-guide')
    localStorage.removeItem('diceframe:guide:focus-guide')
  })

  it('renders a registered page guide and steps through to completion', async () => {
    const tour = useGuidedTour()
    const unregister = tour.register('spec-guide', [
      { id: 'one', titleKey: 'guideDone', bodyKey: 'guideDone' },
      { id: 'two', titleKey: 'guideSkip', bodyKey: 'guideSkip' },
    ], { autoStart: false })
    const wrapper = mount(ContextualGuide, { global: { stubs: { teleport: true } } })
    expect(wrapper.find('[data-testid="contextual-guide"]').exists()).toBe(false)

    expect(tour.startCurrent()).toBe(true)
    await nextTick()
    expect(wrapper.find('[data-testid="contextual-guide"]').exists()).toBe(true)

    await wrapper.find('[data-testid="contextual-guide-next"]').trigger('click')
    await nextTick()
    expect(wrapper.text()).toContain('2 / 2')

    await wrapper.find('[data-testid="contextual-guide-next"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-testid="contextual-guide"]').exists()).toBe(false)
    expect(localStorage.getItem('diceframe:guide:spec-guide')).toBe('done')
    await Promise.resolve()
    await Promise.resolve()
    expect(updateMock).toHaveBeenCalledWith({ completed_tours: ['spec-guide'] })
    unregister()
    wrapper.unmount()
  })

  it('auto-starts a newly registered guide once for a first visit', async () => {
    const tour = useGuidedTour()
    const unregister = tour.register('auto-guide', [
      { id: 'one', titleKey: 'guideDone', bodyKey: 'guideDone' },
    ], { autoStart: true, delayMs: 0 })
    await new Promise(resolve => setTimeout(resolve, 10))
    await nextTick()
    expect(tour.active.value).toBe(true)
    unregister()
    localStorage.removeItem('diceframe:guide:auto-guide')
  })

  it('skips auto-start when server preferences already record the guide as done', async () => {
    let resolveGet!: (value: PreferencesResponse) => void
    const getMock = vi.fn(() => new Promise<PreferencesResponse>((resolve) => { resolveGet = resolve }))
    resetUiPreferencesForTest({ get: getMock, update: updateMock })

    const tour = useGuidedTour()
    const pending = syncUiPreferencesFromServer({ get: getMock, update: updateMock })
    const unregister = tour.register('server-done', [
      { id: 'one', titleKey: 'guideDone', bodyKey: 'guideDone' },
    ], { autoStart: true, delayMs: 0 })
    await new Promise(resolve => setTimeout(resolve, 20))
    expect(tour.active.value).toBe(false)

    resolveGet({ ok: true, preferences: { completed_tours: ['server-done'] } })
    await pending
    await new Promise(resolve => setTimeout(resolve, 20))
    expect(tour.active.value).toBe(false)
    expect(updateMock).not.toHaveBeenCalled()
    unregister()
  })

  it('migrates legacy localStorage completion into server preferences after sync', async () => {
    localStorage.setItem('diceframe:guide:old-guide', 'done')
    let resolveGet!: (value: PreferencesResponse) => void
    const getMock = vi.fn(() => new Promise<PreferencesResponse>((resolve) => { resolveGet = resolve }))
    resetUiPreferencesForTest({ get: getMock, update: updateMock })

    const tour = useGuidedTour()
    const pending = syncUiPreferencesFromServer({ get: getMock, update: updateMock })
    const unregister = tour.register('old-guide', [
      { id: 'one', titleKey: 'guideDone', bodyKey: 'guideDone' },
    ], { autoStart: true, delayMs: 0 })
    resolveGet({ ok: true, preferences: { completed_tours: ['server-tour'] } })
    await pending
    await new Promise(resolve => setTimeout(resolve, 20))

    expect(tour.active.value).toBe(false)
    expect(updateMock).toHaveBeenCalledWith({
      completed_tours: ['server-tour', 'old-guide'],
    })
    unregister()
  })

  it('moves focus into the guide dialog and restores it when skipped', async () => {
    const trigger = document.createElement('button')
    trigger.textContent = 'Start guide'
    document.body.appendChild(trigger)
    trigger.focus()
    expect(document.activeElement).toBe(trigger)
    const tour = useGuidedTour()
    const unregister = tour.register('focus-guide', [
      { id: 'one', titleKey: 'guideDone', bodyKey: 'guideDone' },
    ], { autoStart: false })
    const wrapper = mount(ContextualGuide, { attachTo: document.body })
    expect(tour.startCurrent()).toBe(true)
    await nextTick()
    await nextTick()
    await nextTick()
    const dialog = document.body.querySelector('[role="dialog"]') as HTMLElement | null
    expect(dialog).not.toBeNull()
    expect(document.activeElement).toBe(dialog)

    const nextButton = document.body.querySelector('[data-testid="contextual-guide-next"]') as HTMLButtonElement | null
    expect(nextButton).not.toBeNull()
    nextButton!.click()
    await nextTick()
    expect(document.activeElement).toBe(trigger)
    unregister()
    wrapper.unmount()
    trigger.remove()
  })
})

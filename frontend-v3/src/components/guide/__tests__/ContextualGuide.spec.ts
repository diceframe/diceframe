import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'
import ContextualGuide from '../ContextualGuide.vue'
import { resetGuidedTourForTest, useGuidedTour } from '../useGuidedTour'

describe('ContextualGuide', () => {
  afterEach(() => {
    resetGuidedTourForTest()
    localStorage.removeItem('diceframe:guide:spec-guide')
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
})

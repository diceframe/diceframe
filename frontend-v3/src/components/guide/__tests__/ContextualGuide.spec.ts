import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { describe, expect, it } from 'vitest'
import ContextualGuide from '../ContextualGuide.vue'

describe('ContextualGuide', () => {
  it('steps through guide cards, exposes start, and finishes the tour', async () => {
    const wrapper = mount(ContextualGuide, {
      props: {
        guideId: 'spec-guide',
        steps: [
          { id: 'one', titleKey: 'guideDone', bodyKey: 'guideDone' },
          { id: 'two', titleKey: 'guideSkip', bodyKey: 'guideSkip' },
        ],
      },
    })
    expect(wrapper.find('[data-testid="contextual-guide"]').exists()).toBe(false)
    ;(wrapper.vm as unknown as { start: () => void }).start()
    await nextTick()
    expect(wrapper.find('[data-testid="contextual-guide"]').exists()).toBe(true)
    expect(wrapper.emitted('started')).toEqual([['spec-guide']])

    await wrapper.find('[data-testid="contextual-guide-next"]').trigger('click')
    await nextTick()
    expect(wrapper.text()).toContain('2 / 2')

    await wrapper.find('[data-testid="contextual-guide-next"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-testid="contextual-guide"]').exists()).toBe(false)
    expect(wrapper.emitted('finished')).toEqual([['spec-guide']])
    wrapper.unmount()
  })
})

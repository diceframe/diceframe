import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import DepthControl from '../components/DepthControl.vue'
import { useAppLocale } from '@/lib/i18n'

describe('DepthControl', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  afterEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders two layers by default and labels them from workbenchDepth', () => {
    const { t } = useAppLocale()
    const wrapper = mount(DepthControl, { props: { modelValue: 'guided' } })
    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs).toHaveLength(2)
    expect(tabs.map((tab) => tab.text())).toEqual([t('workbenchDepth.guided'), t('workbenchDepth.full')])
    const root = wrapper.find('[data-testid="workbench-depth"]')
    expect(root.attributes('aria-label')).toBe(t('workbenchDepth.label'))
    expect(wrapper.find('[data-testid="workbench-depth"] [role="tab"][aria-selected="true"]').text()).toBe(t('workbenchDepth.guided'))
  })

  it('renders the workshop layer only when it is passed in', () => {
    const { t } = useAppLocale()
    const wrapper = mount(DepthControl, {
      props: { modelValue: 'guided', layers: ['guided', 'full', 'workshop'] },
    })
    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs).toHaveLength(3)
    expect(tabs[2]?.text()).toBe(t('workbenchDepth.workshop'))
  })

  it('emits update:modelValue when another layer is clicked', async () => {
    const wrapper = mount(DepthControl, { props: { modelValue: 'guided' } })
    await wrapper.findAll('[role="tab"]')[1]!.trigger('mousedown', { button: 0 })
    await nextTick()
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['full'])
  })

  it('emits update:modelValue from keyboard navigation', async () => {
    const wrapper = mount(DepthControl, {
      props: { modelValue: 'guided', layers: ['guided', 'full', 'workshop'] },
      attachTo: document.body,
    })
    const tabs = wrapper.findAll('[role="tab"]')
    const first = tabs[0]!.element as HTMLElement
    first.focus()
    await nextTick()
    first.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true }))
    await nextTick()
    await nextTick()
    await nextTick()
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['full'])
    wrapper.unmount()
  })
})

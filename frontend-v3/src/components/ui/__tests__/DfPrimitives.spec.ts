import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import DfButton from '../DfButton.vue'
import DfCard from '../DfCard.vue'
import DfModal from '../DfModal.vue'
import DfSelect from '../DfSelect.vue'
import DfSwitch from '../DfSwitch.vue'
import DfTabs from '../DfTabs.vue'

describe('UI Primitives', () => {
  it('DfSwitch toggles via Reka UI SwitchRoot and emits update:modelValue', async () => {
    const wrapper = mount(DfSwitch, {
      props: { modelValue: false, label: 'Enable FX' },
    })

    const btn = wrapper.find('button[role="switch"]')
    expect(btn.exists()).toBe(true)
    expect(btn.attributes('aria-checked')).toBe('false')

    await btn.trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([true])
  })

  it('DfTabs renders tab buttons and emits update:modelValue on click', async () => {
    const wrapper = mount(DfTabs, {
      props: {
        modelValue: 'a',
        items: [
          { id: 'a', label: 'Tab A', count: 2 },
          { id: 'b', label: 'Tab B' },
        ],
      },
    })

    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs).toHaveLength(2)
    expect(tabs[0].text()).toContain('Tab A')
    expect(tabs[0].text()).toContain('2')

    await tabs[1].trigger('mousedown', { button: 0 })
    await nextTick()
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['b'])
  })

  it('DfSelect renders options and emits updated string value', async () => {
    const wrapper = mount(DfSelect, {
      props: {
        modelValue: 'recent',
        options: [
          { value: 'recent', label: 'Recent' },
          { value: 'name', label: 'Name' },
        ],
      },
    })

    const select = wrapper.find('select')
    await select.setValue('name')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['name'])
  })

  it('DfCard renders default slot and applies interactive / padded styling', () => {
    const wrapper = mount(DfCard, {
      props: { interactive: true, padded: true },
      slots: { default: '<p class="body">Hello</p>' },
    })
    expect(wrapper.find('.body').text()).toBe('Hello')
    expect(wrapper.classes()).toContain('df-glass-panel')
    expect(wrapper.classes()).toContain('cursor-pointer')
  })

  it('DfModal renders title and slot inside Reka UI Dialog when open', async () => {
    i18n.global.locale.value = 'en'
    const wrapper = mount(DfModal, {
      props: { open: true, title: 'Settings Dialog', subtitle: 'Desc' },
      slots: { default: '<div class="modal-body">Inside</div>' },
      attachTo: document.body,
    })
    await nextTick()
    expect(document.body.textContent).toContain('Settings Dialog')
    expect(document.body.textContent).toContain('Inside')
    const close = document.body.querySelector('[role="dialog"] button[aria-label]')
    expect(close?.getAttribute('aria-label')).toBe(i18n.global.t('close'))
    wrapper.unmount()
  })

  it('DfModal localizes the hidden Dialog title and description when untitled', async () => {
    i18n.global.locale.value = 'en'
    const wrapper = mount(DfModal, {
      props: { open: true },
      slots: { default: '<div>Body</div>' },
      attachTo: document.body,
    })
    await nextTick()
    const dialog = document.body.querySelector('[role="dialog"]')
    expect(dialog?.textContent).toContain(i18n.global.t('dialogTitle'))
    expect(dialog?.textContent).toContain(i18n.global.t('dialogContent'))
    wrapper.unmount()
  })

  it('DfButton marks loading buttons busy and disabled', () => {
    const loading = mount(DfButton, { props: { loading: true }, slots: { default: 'Saving' } })
    expect(loading.find('button').attributes('disabled')).toBeDefined()
    expect(loading.find('button').attributes('aria-busy')).toBe('true')
    const idle = mount(DfButton, { slots: { default: 'Go' } })
    expect(idle.find('button').attributes('aria-busy')).toBeUndefined()
  })
})

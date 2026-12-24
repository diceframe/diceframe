import { defineComponent, h, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import DfButton from '../DfButton.vue'
import DfField from '../DfField.vue'
import DfInput from '../DfInput.vue'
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

  it('DfSelect forwards id/aria/required/name attrs to the inner select and keeps class on the select', () => {
    const wrapper = mount(DfSelect, {
      props: { modelValue: 'a', class: 'w-40' },
      attrs: {
        id: 'role-select',
        name: 'role',
        required: true,
        'aria-describedby': 'role-hint',
        'aria-invalid': 'true',
        'aria-required': 'true',
      },
      slots: {
        default: '<option value="a">A</option>',
      },
    })

    const select = wrapper.find('select')
    expect(select.attributes('id')).toBe('role-select')
    expect(select.attributes('name')).toBe('role')
    expect(select.attributes('required')).toBeDefined()
    expect(select.attributes('aria-describedby')).toBe('role-hint')
    expect(select.attributes('aria-invalid')).toBe('true')
    expect(select.attributes('aria-required')).toBe('true')
    expect(select.classes()).toContain('w-40')
    expect(wrapper.attributes('id')).toBeUndefined()
    expect(wrapper.classes()).toContain('w-40')
  })

  it('DfSelect moves width/flex utilities from class onto the wrapper so inline filters do not wrap as full-width blocks', () => {
    const auto = mount(DfSelect, {
      props: { modelValue: 'a', class: 'h-7 w-auto rounded-lg' },
      slots: { default: '<option value="a">A</option>' },
    })
    expect(auto.classes()).toContain('w-auto')
    expect(auto.classes()).not.toContain('w-full')
    expect(auto.find('select').classes()).toContain('w-auto')

    const flex = mount(DfSelect, {
      props: { modelValue: 'a', class: 'flex-1' },
      slots: { default: '<option value="a">A</option>' },
    })
    expect(flex.classes()).toContain('flex-1')
    expect(flex.classes()).not.toContain('w-full')

    const plain = mount(DfSelect, {
      props: { modelValue: 'a' },
      slots: { default: '<option value="a">A</option>' },
    })
    expect(plain.classes()).toContain('w-full')
  })

  it('DfInput honors the v-model.number modifier on component usage', async () => {
    const Host = defineComponent({
      components: { DfInput },
      template: '<DfInput v-model.number="value" />',
      setup() {
        const value = ref<string | number>('')
        return { value }
      },
    })
    const wrapper = mount(Host)
    await wrapper.find('input').setValue('42')
    expect((wrapper.vm as unknown as { value: string | number }).value).toBe(42)
  })

  it('DfSelect integrates with DfField slot ids so the label and hint target the inner select', () => {
    const Host = defineComponent({
      setup() {
        return () => h(DfField, { label: 'Role', forId: 'role', hint: 'Pick one' }, {
          default: (slot: { id: string; hintId: string; errorId: string; invalid: boolean; required: boolean }) =>
            h(DfSelect, {
              id: slot.id,
              modelValue: 'a',
              'aria-describedby': slot.invalid ? slot.errorId : slot.hintId,
              'aria-invalid': slot.invalid ? 'true' : undefined,
              'aria-required': slot.required ? 'true' : undefined,
            }, () => [h('option', { value: 'a' }, 'A')]),
        })
      },
    })
    const wrapper = mount(Host)

    expect(wrapper.find('label').attributes('for')).toBe('role')
    const select = wrapper.find('select')
    expect(select.attributes('id')).toBe('role')
    expect(select.attributes('aria-describedby')).toBe(wrapper.find('#role-hint').attributes('id'))
    expect(wrapper.find('#role-hint').text()).toBe('Pick one')
  })

  it('DfInput forwards id/aria attrs to the inner input and emits updates', async () => {
    const wrapper = mount(DfInput, {
      props: { modelValue: 'old' },
      attrs: {
        id: 'name-input',
        name: 'display_name',
        'aria-describedby': 'name-hint',
        'aria-invalid': 'true',
        'aria-required': 'true',
      },
    })

    const input = wrapper.find('input')
    expect(wrapper.element.tagName).toBe('INPUT')
    expect(input.attributes('id')).toBe('name-input')
    expect(input.attributes('name')).toBe('display_name')
    expect(input.attributes('aria-describedby')).toBe('name-hint')
    expect(input.attributes('aria-invalid')).toBe('true')
    expect(input.attributes('aria-required')).toBe('true')

    await input.setValue('new')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['new'])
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

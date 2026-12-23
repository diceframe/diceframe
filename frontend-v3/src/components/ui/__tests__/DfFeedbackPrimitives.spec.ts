import { defineComponent, h, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { Inbox, LayoutList } from 'lucide-vue-next'
import { describe, expect, it } from 'vitest'
import DfAlert from '../DfAlert.vue'
import DfBadge from '../DfBadge.vue'
import DfEmptyState from '../DfEmptyState.vue'
import DfField from '../DfField.vue'
import DfSegmented from '../DfSegmented.vue'

describe('DfAlert', () => {
  it('renders title, default and action slots with an accessible icon and title', () => {
    const wrapper = mount(DfAlert, {
      props: { variant: 'danger', title: 'Roll failed' },
      slots: {
        default: '<p class="alert-body">Server unreachable</p>',
        action: '<button class="alert-action" type="button">Retry</button>',
      },
    })

    expect(wrapper.attributes('role')).toBe('alert')
    expect(wrapper.text()).toContain('Roll failed')
    expect(wrapper.find('.alert-body').text()).toBe('Server unreachable')
    expect(wrapper.find('.alert-action').exists()).toBe(true)
    expect(wrapper.attributes('class')).toContain('var(--danger-soft)')

    const icon = wrapper.find('svg')
    expect(icon.exists()).toBe(true)
    expect(icon.attributes('aria-hidden')).toBe('true')

    const title = wrapper.find('[id]')
    expect(title.text()).toBe('Roll failed')
    expect(wrapper.attributes('aria-labelledby')).toBe(title.attributes('id'))
  })

  it.each([
    ['info', 'status'],
    ['success', 'status'],
    ['warning', 'alert'],
    ['danger', 'alert'],
  ] as const)('defaults %s variant to role="%s"', (variant, expectedRole) => {
    const wrapper = mount(DfAlert, {
      props: { variant, title: 'Notice' },
      slots: { default: 'Body copy' },
    })
    expect(wrapper.attributes('role')).toBe(expectedRole)
    expect(wrapper.attributes('class')).toContain(`var(--${variant}-soft)`)
  })

  it('allows overriding the computed role', () => {
    const wrapper = mount(DfAlert, {
      props: { variant: 'danger', role: 'note', title: 'Inline note' },
    })
    expect(wrapper.attributes('role')).toBe('note')
  })
})

describe('DfEmptyState', () => {
  it('renders icon, title, description, and default/action slots centered', () => {
    const wrapper = mount(DfEmptyState, {
      props: {
        icon: Inbox,
        title: 'No adventures yet',
        description: 'Create one to begin your next session.',
      },
      slots: {
        default: '<span class="empty-extra">Saved drafts appear here.</span>',
        action: '<button class="empty-action" type="button">New adventure</button>',
      },
    })

    expect(wrapper.classes()).toContain('text-center')
    expect(wrapper.text()).toContain('No adventures yet')
    expect(wrapper.text()).toContain('Create one to begin your next session.')
    expect(wrapper.find('.empty-extra').text()).toBe('Saved drafts appear here.')
    expect(wrapper.find('.empty-action').text()).toBe('New adventure')

    const iconWrap = wrapper.find('[aria-hidden="true"]')
    expect(iconWrap.exists()).toBe(true)
    expect(iconWrap.find('svg').exists()).toBe(true)
  })

  it('omits the icon wrapper when no icon is provided', () => {
    const wrapper = mount(DfEmptyState, { props: { title: 'Nothing here' } })
    expect(wrapper.find('[aria-hidden="true"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Nothing here')
  })
})

describe('DfField', () => {
  it('associates label/for and hint/error ids via forId without mutating the slotted control', async () => {
    const wrapper = mount(DfField, {
      props: { label: 'Email', forId: 'email', hint: 'Used for sign-in', required: true },
      slots: {
        default: '<input id="email" class="slotted-control" aria-describedby="email-hint" />',
      },
    })

    const label = wrapper.find('label')
    expect(label.attributes('for')).toBe('email')
    expect(label.text()).toContain('Email')
    const requiredMark = label.find('span[aria-hidden="true"]')
    expect(requiredMark.exists()).toBe(true)
    expect(requiredMark.text()).toBe('*')

    const control = wrapper.find('input#email')
    expect(control.exists()).toBe(true)
    expect(control.classes()).toContain('slotted-control')
    expect(control.attributes('aria-describedby')).toBe('email-hint')

    expect(wrapper.find('#email-hint').text()).toBe('Used for sign-in')
    expect(wrapper.find('#email-error').exists()).toBe(false)
    expect(wrapper.attributes('data-df-field-error-id')).toBe('email-error')

    await wrapper.setProps({ error: 'Email is required' })
    const error = wrapper.find('#email-error')
    expect(error.exists()).toBe(true)
    expect(error.text()).toBe('Email is required')
    expect(error.attributes('role')).toBe('alert')
    expect(wrapper.find('#email-hint').exists()).toBe(false)
  })

  it('renders a generated hint id when forId is omitted and hides label when absent', () => {
    const wrapper = mount(DfField, {
      props: { hint: 'Optional hint' },
      slots: { default: '<input class="bare" />' },
    })

    expect(wrapper.find('label').exists()).toBe(false)
    const hint = wrapper.find('p[id$="-hint"]')
    expect(hint.exists()).toBe(true)
    expect(hint.text()).toBe('Optional hint')
    expect(wrapper.attributes('data-df-field-hint-id')).toBe(hint.attributes('id'))
  })

  it('exposes slot props so the slotted control associates with the label without forId', async () => {
    const errorText = ref('')
    const Host = defineComponent({
      setup() {
        return () => h(DfField, {
          label: 'Email',
          hint: 'Used for sign-in',
          required: true,
          error: errorText.value,
        }, {
          default: (slot: { id: string; hintId: string; errorId: string; invalid: boolean; required: boolean }) =>
            h('input', {
              id: slot.id,
              'aria-describedby': slot.invalid ? slot.errorId : slot.hintId,
              'aria-invalid': slot.invalid ? 'true' : undefined,
              'aria-required': slot.required ? 'true' : undefined,
            }),
        })
      },
    })
    const wrapper = mount(Host)
    const label = wrapper.find('label')
    const input = wrapper.find('input')
    const generatedId = input.attributes('id')

    expect(generatedId).toBeTruthy()
    expect(label.attributes('for')).toBe(generatedId)
    expect(wrapper.attributes('data-df-field-id')).toBe(generatedId)
    expect(input.attributes('aria-describedby')).toBe(wrapper.find('p[id$="-hint"]').attributes('id'))
    expect(input.attributes('aria-required')).toBe('true')
    expect(input.attributes('aria-invalid')).toBeUndefined()
    expect(wrapper.attributes('data-df-field-required')).toBe('true')

    errorText.value = 'Email is required'
    await nextTick()
    const error = wrapper.find('p[id$="-error"]')
    expect(error.exists()).toBe(true)
    expect(error.attributes('role')).toBe('alert')
    expect(label.attributes('for')).toBe(generatedId)
    expect(input.attributes('aria-describedby')).toBe(error.attributes('id'))
    expect(input.attributes('aria-invalid')).toBe('true')
    expect(wrapper.attributes('data-df-field-invalid')).toBe('true')
  })
})

describe('DfBadge', () => {
  it('renders slot content with neutral tokens by default', () => {
    const wrapper = mount(DfBadge, { slots: { default: 'Draft' } })
    expect(wrapper.text()).toBe('Draft')
    expect(wrapper.attributes('class')).toContain('var(--bg-surface-2)')
    expect(wrapper.classes()).toContain('h-5')
  })

  it.each([
    ['neutral', 'var(--bg-surface-2)'],
    ['info', 'var(--info-soft)'],
    ['success', 'var(--success-soft)'],
    ['warning', 'var(--warning-soft)'],
    ['danger', 'var(--danger-soft)'],
    ['accent', 'var(--accent-soft)'],
  ] as const)('applies %s variant tokens', (variant, expectedToken) => {
    const wrapper = mount(DfBadge, { props: { variant }, slots: { default: 'Label' } })
    expect(wrapper.attributes('class')).toContain(expectedToken)
  })

  it('renders a decorative dot and md size classes', () => {
    const wrapper = mount(DfBadge, {
      props: { variant: 'success', size: 'md', dot: true },
      slots: { default: 'Online' },
    })
    expect(wrapper.classes()).toContain('h-6')
    const dot = wrapper.find('span[aria-hidden="true"]')
    expect(dot.exists()).toBe(true)
    expect(dot.classes()).toContain('rounded-full')
    expect(dot.classes()).toContain('bg-current')
  })
})

describe('DfSegmented', () => {
  const baseOptions = [
    { id: 'all', label: 'All' },
    { id: 'active', label: 'Active' },
    { id: 'archived', label: 'Archived', disabled: true },
  ]

  it('renders grouped buttons whose aria-pressed reflects modelValue and emits selection', async () => {
    const wrapper = mount(DfSegmented, {
      props: { modelValue: 'all', options: baseOptions, ariaLabel: 'Filter' },
    })

    expect(wrapper.attributes('role')).toBe('group')
    expect(wrapper.attributes('aria-label')).toBe('Filter')

    const buttons = wrapper.findAll('button[data-df-segmented-option]')
    expect(buttons).toHaveLength(3)
    expect(buttons.every(button => button.attributes('type') === 'button')).toBe(true)
    expect(buttons[0].attributes('aria-pressed')).toBe('true')
    expect(buttons[1].attributes('aria-pressed')).toBe('false')
    expect(buttons[0].attributes('class')).toContain('var(--accent-soft)')
    expect(buttons[1].attributes('class')).toContain('var(--bg-surface-2)')
    expect(buttons[0].classes()).toContain('h-8')

    await buttons[1].trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['active'])
  })

  it('ignores clicks on disabled options and reflects disabled attributes', async () => {
    const wrapper = mount(DfSegmented, {
      props: { modelValue: 'all', options: baseOptions },
    })
    const disabled = wrapper.find('button[data-df-segmented-option="archived"]')
    expect(disabled.attributes('disabled')).toBeDefined()
    expect(disabled.attributes('aria-pressed')).toBe('false')

    await disabled.trigger('click')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  })

  it('supports arrow-key selection, skips disabled options, and renders icons/sizes', async () => {
    const wrapper = mount(DfSegmented, {
      attachTo: document.body,
      props: {
        modelValue: 'all',
        size: 'sm',
        options: [
          { id: 'all', label: 'All', icon: LayoutList },
          { id: 'active', label: 'Active' },
          { id: 'archived', label: 'Archived', disabled: true },
          { id: 'mine', label: 'Mine' },
        ],
      },
    })

    const buttons = wrapper.findAll('button[data-df-segmented-option]')
    expect(buttons[0].classes()).toContain('h-7')
    const icon = buttons[0].find('svg')
    expect(icon.exists()).toBe(true)
    expect(icon.attributes('aria-hidden')).toBe('true')

    const first = buttons[0].element as HTMLButtonElement
    first.focus()
    await nextTick()
    await buttons[0].trigger('keydown', { key: 'ArrowRight' })
    await nextTick()
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['active'])
    expect(document.activeElement).toBe(buttons[1].element)

    await buttons[1].trigger('keydown', { key: 'ArrowRight' })
    await nextTick()
    expect(wrapper.emitted('update:modelValue')?.[1]).toEqual(['mine'])
    expect(document.activeElement).toBe(buttons[3].element)

    wrapper.unmount()
  })
})

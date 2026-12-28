import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DfPageShell from '../DfPageShell.vue'

describe('DfPageShell', () => {
  it('renders default wide shell with header, subtitle and actions', () => {
    const wrapper = mount(DfPageShell, {
      props: { title: 'Campaigns', subtitle: 'All tables' },
      slots: { default: '<p class="body">Body</p>', actions: '<button class="action">New</button>' },
    })
    const root = wrapper.find('div')
    expect(root.classes()).toEqual(expect.arrayContaining(['mx-auto', 'w-full', 'px-4', 'sm:px-6', 'md:px-10', 'py-5', 'sm:py-7', 'space-y-5', 'sm:space-y-6', 'max-w-[1520px]']))
    expect(root.classes()).not.toContain('max-w-[1200px]')
    expect(wrapper.find('h1').text()).toBe('Campaigns')
    expect(wrapper.find('h1').classes()).toContain('sm:truncate')
    expect(wrapper.text()).toContain('All tables')
    expect(wrapper.find('.body').exists()).toBe(true)
    expect(wrapper.find('.action').exists()).toBe(true)
    expect(wrapper.find('header').classes()).toContain('space-y-4')
  })

  it('applies narrow max width', () => {
    const wrapper = mount(DfPageShell, { props: { title: 'Settings', narrow: true } })
    expect(wrapper.find('div').classes()).toContain('max-w-[1200px]')
  })

  it('hides header when hide-header is set', () => {
    const wrapper = mount(DfPageShell, { props: { title: 'Studio', hideHeader: true } })
    expect(wrapper.find('header').exists()).toBe(false)
  })

  it('dense variant uses compact padding, spacing and header rhythm', () => {
    const wrapper = mount(DfPageShell, {
      props: { title: 'Creator Studio', dense: true },
      slots: { actions: '<button>Save</button>' },
    })
    const root = wrapper.find('div')
    expect(root.classes()).toEqual(expect.arrayContaining(['px-3', 'sm:px-4', 'md:px-6', 'py-3', 'sm:py-4', 'space-y-3', 'max-w-[1520px]']))
    expect(root.classes()).not.toContain('sm:px-6')
    expect(root.classes()).not.toContain('sm:py-7')
    expect(root.classes()).not.toContain('sm:space-y-6')
    const header = wrapper.find('header')
    expect(header.classes()).toContain('space-y-2.5')
    expect(header.find('div').classes()).toContain('gap-3')
  })

  it('fullBleed variant drops max width and horizontal padding but keeps vertical padding', () => {
    const wrapper = mount(DfPageShell, {
      props: { title: 'Map', fullBleed: true },
      slots: { default: '<canvas class="canvas" />' },
    })
    const root = wrapper.find('div')
    expect(root.classes()).toContain('w-full')
    expect(root.classes()).toContain('py-7')
    expect(root.classes()).toContain('space-y-6')
    expect(root.classes().some(c => c.startsWith('max-w-'))).toBe(false)
    expect(root.classes()).not.toContain('px-4')
    expect(root.classes()).not.toContain('sm:px-6')
    expect(root.classes()).not.toContain('md:px-10')
    expect(wrapper.find('header').classes()).toEqual(expect.arrayContaining(['px-4', 'sm:px-6', 'md:px-10']))
  })

  it('supports dense + fullBleed together', () => {
    const wrapper = mount(DfPageShell, { props: { fullBleed: true, dense: true } })
    const root = wrapper.find('div')
    expect(root.classes()).toEqual(expect.arrayContaining(['w-full', 'py-4', 'space-y-3']))
    expect(root.classes().some(c => c.startsWith('max-w-'))).toBe(false)
    expect(wrapper.find('header').exists()).toBe(false)
  })
})

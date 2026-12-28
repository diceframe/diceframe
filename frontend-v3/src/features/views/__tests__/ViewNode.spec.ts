import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import ViewNode from '../ViewNode.vue'

function mountNode(node: Record<string, unknown>) {
  return mount(ViewNode, {
    props: { node: node as never },
    global: { plugins: [i18n] },
  })
}

describe('ViewNode renderer', () => {
  it('renders text, number, meter, badge and list components', () => {
    const wrapper = mountNode({
      component: 'card',
      title: 'Relic',
      badge: 'rare',
      footer: 'footer',
      children: [
        { component: 'text', text: 'Hello **world**' },
        { component: 'number', value: 3, label: 'Charges', signed: true },
        { component: 'meter', value: 2, min: 0, max: 4, label: 'Power' },
        { component: 'badge', label: 'Rare', tone: 'success' },
        { component: 'list', items: ['one', 'two'], ordered: true },
        { component: 'table', columns: ['A', 'B'], rows: [['x', 1]] },
        { component: 'dice_roll', label: 'Roll', value: 4, notation: '1d6' },
      ],
    })
    expect(wrapper.text()).toContain('Relic')
    expect(wrapper.text()).toContain('Hello **world**')
    expect(wrapper.text()).toContain('+3')
    expect(wrapper.text()).toContain('2 / 4')
    expect(wrapper.text()).toContain('Rare')
    expect(wrapper.find('ol').exists()).toBe(true)
    expect(wrapper.find('table').exists()).toBe(true)
    expect(wrapper.text()).toContain('1d6')
  })

  it('renders rich_text with whitelisted tags only and escapes script payloads', () => {
    const wrapper = mountNode({
      component: 'rich_text',
      text: '**bold** <script>alert(1)</script> {{ x }}',
    })
    expect(wrapper.find('strong').text()).toBe('bold')
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.text()).toContain('<script>alert(1)</script>')
    expect(wrapper.html()).not.toContain('v-html')
  })

  it('renders unknown components as a text fallback and emits a diagnostic', () => {
    const wrapper = mountNode({ component: 'html', html: '<script>alert(1)</script>' })
    expect(wrapper.text()).toContain(i18n.global.t('views.unsupportedComponent', { component: 'html' }))
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.emitted('diagnostic')?.[0]).toEqual(['view_render_fallback:html'])
  })

  it('emits structured action bindings for buttons and selects', async () => {
    const button = mountNode({
      component: 'button',
      label: 'Activate',
      action: { type: 'mechanics.action', action: 'module:demo:ui.activate', params: { n: 1 } },
    })
    await button.find('button').trigger('click')
    expect(button.emitted('action')?.[0]).toEqual([
      { type: 'mechanics.action', action: 'module:demo:ui.activate', params: { n: 1 } },
    ])

    const select = mountNode({
      component: 'select',
      label: 'Pick',
      options: [{ value: 'a', label: 'A' }, { value: 'b', label: 'B' }],
      action: { type: 'intent', name: 'attack', arguments: { target: 'x' } },
    })
    await select.find('select').setValue('b')
    expect(select.emitted('action')?.[0]).toEqual([
      { type: 'intent', name: 'attack', arguments: { target: 'x', value: 'b' } },
    ])
  })

  it('keeps legacy declarative node shapes working', async () => {
    const wrapper = mountNode({
      component: 'group',
      label: 'Legacy',
      children: [
        { component: 'text', label: 'HP', projected_value: 7 },
        { component: 'progress', label: 'Mana', projected_value: 3, max: 10 },
        { component: 'button', label: 'Go', action: 'legacy_go', arguments: { step: 1 } },
      ],
    })
    expect(wrapper.text()).toContain('HP: 7')
    expect(wrapper.text()).toContain('3 / 10')
    await wrapper.find('button').trigger('click')
    expect(wrapper.emitted('action')?.[0]).toEqual([
      { type: 'intent', name: 'legacy_go', arguments: { step: 1 } },
    ])
  })
})

import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import CenterViews from '@/features/creator/workbench/CenterViews.vue'

const adventure = {
  name: '测试冒险',
  start_node_ids: ['s1'],
  nodes: [
    { id: 's1', type: 'scene', name: '开场', description: '', transitions: [{ to: 's2', condition: { flag: 'x' } }] },
    { id: 's2', type: 'scene', name: '第二幕', description: '', transitions: [] },
  ],
}
const files = { 'adventures/p/adventure.json': JSON.stringify(adventure) }

function render() {
  return mount(CenterViews, {
    props: {
      files,
      kind: 'adventure',
      zh: true,
      view: 'scenes' as const,
      path: 'adventures/p/adventure.json',
      revision: 1,
      busy: false,
    },
  })
}

describe('scene editor', () => {
  it('shows node cards, start flag and transition targets', () => {
    const wrapper = render()
    expect(wrapper.findAll('.cw-card').length).toBe(2)
    expect(wrapper.text()).toContain('开场')
    const checks = wrapper.findAll('input[type="checkbox"]')
    expect((checks[0].element as HTMLInputElement).checked).toBe(true)
    const targets = wrapper.find('select.cw-multiselect')
    const values = Array.from((targets.element as HTMLSelectElement).options).map(option => option.value)
    expect(values).toEqual(['s2'])
  })

  it('removing a node cleans dangling transitions and start ids on save', async () => {
    const wrapper = render()
    const deleteButtons = wrapper.findAll('.cw-link.danger')
    expect(deleteButtons.length).toBe(2)
    await deleteButtons[1].trigger('click')
    const save = wrapper.findAll('button').find(button => button.text().includes('保存'))
    expect(save).toBeTruthy()
    await save!.trigger('click')
    const emitted = wrapper.emitted('save')!.at(-1)! as [string, string]
    expect(emitted[0]).toBe('adventures/p/adventure.json')
    const payload = JSON.parse(emitted[1]) as { nodes: Array<{ id: string; transitions: unknown[] }>; start_node_ids: string[] }
    expect(payload.nodes.length).toBe(1)
    expect(payload.nodes[0].transitions).toEqual([])
    expect(payload.start_node_ids).toEqual(['s1'])
  })
})
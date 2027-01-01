import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import CombatItemPanel from '../CombatItemPanel.vue'

describe('combat item area aim', () => {
  it('asks for an angle on the grid and submits a zero-degree aim', async () => {
    const wrapper = mount(CombatItemPanel, {
      global: { plugins: [i18n] },
      props: {
        gridMode: true,
        action: {
          type: 'activate_item', actor_id: 'player:u1',
          items: [{ item_ref: 'item:horn_of_blasting', name: 'Horn', target: 'area', area_aim: 'angle' }],
        },
      },
    })
    const activate = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('combatActivateItemBtn')))!
    expect(activate.attributes('disabled')).toBeDefined()
    await wrapper.get('input[type="number"]').setValue('0')
    await activate.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'activate_item', actor_id: 'player:u1', item_ref: 'item:horn_of_blasting', direction_deg: 0,
    })
  })
})

it('requires living targets and stages multiple creatures in selection order', async () => {
  const wrapper = mount(CombatItemPanel, {
    global: { plugins: [i18n] },
    props: {
      action: {
        type: 'activate_item', actor_id: 'p1',
        items: [{ item_ref: 'item:mace_of_terror', name: 'Mace', target: 'creatures' }],
        targets: [
          { actor_id: 'a', name: 'A', side: 'enemy' },
          { actor_id: 'b', name: 'B', side: 'enemy' },
          { actor_id: 'c', name: 'C', side: 'enemy', is_dead: true },
        ],
      },
    },
  })
  const activate = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('combatActivateItemBtn')))!
  expect(activate.attributes('disabled')).toBeDefined()
  const targets = wrapper.findAll('button[aria-pressed]')
  expect(targets).toHaveLength(2)
  await targets[1]!.trigger('click')
  await targets[0]!.trigger('click')
  await activate.trigger('click')
  expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
    type: 'activate_item', actor_id: 'p1', item_ref: 'item:mace_of_terror', target_ids: ['b', 'a'],
  })
  wrapper.unmount()
})

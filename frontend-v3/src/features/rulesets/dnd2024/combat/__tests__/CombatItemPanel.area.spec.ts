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

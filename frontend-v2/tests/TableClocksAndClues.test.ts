import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'

const memStore = new Map<string, string>()
vi.stubGlobal('localStorage', {
  getItem: (key: string) => memStore.get(key) ?? null,
  setItem: (key: string, value: string) => { memStore.set(key, String(value)) },
  removeItem: (key: string) => { memStore.delete(key) },
  clear: () => { memStore.clear() },
})

import TableClocksAndClues from '../src/components/play/TableClocksAndClues.vue'

describe('TableClocksAndClues', () => {
  beforeEach(() => {
    memStore.clear()
  })

  it('adds, steps and persists progress clocks and clues per gameKey', async () => {
    const wrapper = mount(TableClocksAndClues, { props: { gameKey: 'web|room1|bot' } })
    const inputs = wrapper.findAll('input')
    await inputs[0].setValue('警戒值')
    await wrapper.findAll('.tool-add-row button')[0].trigger('click')
    expect(wrapper.text()).toContain('警戒值')
    expect(wrapper.text()).toContain('0 / 4')

    await wrapper.findAll('.clock-actions button')[1].trigger('click')
    expect(wrapper.text()).toContain('1 / 4')

    await inputs[1].setValue('地下室发现血迹')
    await wrapper.findAll('.tool-add-row button')[1].trigger('click')
    expect(wrapper.text()).toContain('地下室发现血迹')

    // 重新挂载后自动从 localStorage 恢复
    const remounted = mount(TableClocksAndClues, { props: { gameKey: 'web|room1|bot' } })
    expect(remounted.text()).toContain('警戒值')
    expect(remounted.text()).toContain('1 / 4')
    expect(remounted.text()).toContain('地下室发现血迹')
  })
})

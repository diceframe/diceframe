import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import SheetProposalsPanel from '../src/features/admin/SheetProposalsPanel.vue'
import { i18n } from '../src/i18n'

function proposal(before: unknown, changes: unknown) {
  return {
    id: 'p1',
    character_name: '阿兰',
    status: 'pending',
    fields: ['equipment'],
    reason: '',
    before: { equipment: before },
    changes: { equipment: changes },
  } as never
}

function mountPanel(p: unknown) {
  return mount(SheetProposalsPanel, {
    global: { plugins: [i18n] },
    props: { proposals: [p as never], canApprove: true },
  })
}

describe('SheetProposalsPanel full diff', () => {
  it('shows both values when a same-named item changes', () => {
    const wrapper = mountPanel(proposal([{ name: 'Longsword', damage: 8 }], [{ name: 'Longsword', damage: 80 }]))
    const text = wrapper.get('[data-testid="sheet-proposal-full"]').text()
    expect(text).toContain('8')
    expect(text).toContain('80')
  })

  it('keeps the fifth array item visible in the full view', () => {
    const all = [1, 2, 3, 4, 5].map(n => ({ name: `item-${n}` }))
    const wrapper = mountPanel(proposal(all, all.slice(0, 4)))
    expect(wrapper.get('[data-testid="sheet-proposal-full"]').text()).toContain('item-5')
  })

  it('renders nested objects and falsy values losslessly', () => {
    const wrapper = mountPanel(proposal({ nested: { v: 0 } }, { nested: { v: null }, flag: false }))
    const text = wrapper.get('[data-testid="sheet-proposal-full"]').text()
    expect(text).toContain('"v": 0')
    expect(text).toContain('null')
    expect(text).toContain('false')
  })
})
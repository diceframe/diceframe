import { mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import ModuleMarketHotShelves from '../ModuleMarketHotShelves.vue'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('fills exactly one resolved grid row per shelf when its container resizes', async () => {
  let columns = 5
  let resize: () => void = () => {}
  const disconnect = vi.fn()
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: () => void) { resize = callback }
    observe() {}
    disconnect = disconnect
  })
  vi.spyOn(window, 'getComputedStyle').mockImplementation(() => ({
    gridTemplateColumns: Array(columns).fill('300px').join(' '),
  } as CSSStyleDeclaration))
  const items = Array.from({ length: 7 }, (_, i) => ({ id: String(i), name: String(i), description: '', version: '1' }))
  const page = mount(ModuleMarketHotShelves, { shallow: true, props: { items, busyIds: [] } })
  for (const count of [5, 2, 1, 8]) {
    columns = count
    resize()
    await nextTick()
    const visible = page.findAll('section').map(s => s.findAll('article').length)
    expect(visible).toEqual([Math.min(count, items.length), Math.min(count, items.length)])
  }
  page.unmount()
  expect(disconnect).toHaveBeenCalled()
})

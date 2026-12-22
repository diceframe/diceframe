import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import SheetBookmarks from '../components/SheetBookmarks.vue'
import { useAppLocale } from '@/lib/i18n'
import type { BookmarkItem } from '../sheetPages'
import type { WorkbenchPage } from '../uiState'

function item(page: WorkbenchPage, over: Partial<BookmarkItem> = {}): BookmarkItem {
  return {
    page,
    labelKey: `workbenchPages.${page}`,
    filled: 1,
    total: 2,
    empty: false,
    issueCount: 0,
    newCount: 0,
    ...over,
  }
}

const ITEMS = ([
  'overview',
  'features',
  'spells',
  'equipment',
  'persona',
] as WorkbenchPage[]).map((page) => item(page))

function press(target: Element, key: string) {
  target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }))
}

describe('SheetBookmarks keyboard navigation', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('moves focus with ArrowRight/ArrowLeft/Home/End and emits the selected page', async () => {
    const wrapper = mount(SheetBookmarks, {
      props: { items: ITEMS, modelValue: 'overview' },
      attachTo: document.body,
    })
    const tab = (page: WorkbenchPage) => wrapper.find(`[data-testid="sheet-bookmark-${page}"]`)
    const overview = tab('overview').element as HTMLElement
    overview.focus()
    expect(document.activeElement).toBe(overview)
    expect(tab('overview').attributes('tabindex')).toBe('0')
    expect(tab('features').attributes('tabindex')).toBe('-1')
    expect(tab('overview').attributes('aria-selected')).toBe('true')

    press(overview, 'ArrowRight')
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['features'])
    expect(document.activeElement).toBe(tab('features').element)

    press(document.activeElement!, 'End')
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['persona'])
    expect(document.activeElement).toBe(tab('persona').element)

    press(document.activeElement!, 'ArrowLeft')
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['equipment'])
    expect(document.activeElement).toBe(tab('equipment').element)

    await wrapper.setProps({ modelValue: 'equipment' })
    press(document.activeElement!, 'Home')
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['overview'])
    expect(document.activeElement).toBe(tab('overview').element)
    wrapper.unmount()
  })

  it('keeps roving tabindex on the active page after selection updates', async () => {
    const wrapper = mount(SheetBookmarks, {
      props: { items: ITEMS, modelValue: 'spells' },
      attachTo: document.body,
    })
    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs.map((node) => node.attributes('tabindex'))).toEqual(['-1', '-1', '0', '-1', '-1'])
    expect(tabs.map((node) => node.attributes('aria-selected'))).toEqual(['false', 'false', 'true', 'false', 'false'])
    await wrapper.find('[data-testid="sheet-bookmark-equipment"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['equipment'])
    wrapper.unmount()
  })

  it('renders the new badge with a text count so it does not rely on color alone', () => {
    const wrapper = mount(SheetBookmarks, {
      props: {
        items: [item('overview'), item('spells', { newCount: 2 })],
        modelValue: 'overview',
      },
    })
    const badge = wrapper.find('[data-testid="sheet-bookmark-spells"] [data-testid="sheet-bookmark-new"]')
    expect(badge.exists()).toBe(true)
    expect(badge.text().length).toBeGreaterThan(1)
    wrapper.unmount()
  })
})

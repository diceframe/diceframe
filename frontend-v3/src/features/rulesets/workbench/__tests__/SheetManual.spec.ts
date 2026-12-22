import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import SheetManual from '../components/SheetManual.vue'
import { useAppLocale } from '@/lib/i18n'
import {
  fighterProjection,
  mageDiff,
  mageProjection,
  unavailableSpellsProjection,
} from './fixtures'
import type { WorkbenchPage } from '../uiState'

describe('SheetManual', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders five bookmarks for the mage sample and opens on the overview page', () => {
    const wrapper = mount(SheetManual, { props: { projection: mageProjection() } })
    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs).toHaveLength(5)
    expect(wrapper.findAll('[role="tab"]').map((tab) => tab.attributes('data-testid'))).toEqual([
      'sheet-bookmark-overview',
      'sheet-bookmark-features',
      'sheet-bookmark-spells',
      'sheet-bookmark-equipment',
      'sheet-bookmark-persona',
    ])
    expect(wrapper.find('[data-testid="sheet-bookmark-overview"]').attributes('aria-selected')).toBe('true')
    expect(wrapper.find('[data-page="overview"]').exists()).toBe(true)
  })

  it('honours a valid activePage and falls back to the first page for an unknown one', () => {
    const spells = mount(SheetManual, { props: { projection: mageProjection(), activePage: 'spells' } })
    expect(spells.find('[data-page="spells"]').exists()).toBe(true)
    expect(spells.find('[data-page="overview"]').exists()).toBe(false)

    const bogus = mount(SheetManual, {
      props: { projection: mageProjection(), activePage: 'bogus' as WorkbenchPage },
    })
    expect(bogus.find('[data-page="overview"]').exists()).toBe(true)
    expect(bogus.find('[data-testid="sheet-bookmark-overview"]').attributes('aria-selected')).toBe('true')
  })

  it('emits page-viewed for the resolved page and hides new badges for seen pages', async () => {
    const wrapper = mount(SheetManual, {
      props: { projection: mageProjection(), diff: mageDiff(), seenPages: ['spells'] },
    })
    expect(wrapper.emitted('page-viewed')?.[0]).toEqual(['overview'])
    expect(wrapper.find('[data-testid="sheet-bookmark-spells"] [data-testid="sheet-bookmark-new"]').exists()).toBe(false)
    await wrapper.setProps({ activePage: 'spells' })
    expect(wrapper.emitted('page-viewed')?.[1]).toEqual(['spells'])
    wrapper.unmount()

    const fresh = mount(SheetManual, { props: { projection: mageProjection(), diff: mageDiff() } })
    expect(fresh.find('[data-testid="sheet-bookmark-spells"] [data-testid="sheet-bookmark-new"]').exists()).toBe(true)
    fresh.unmount()
  })

  it('emits update:activePage when a bookmark is clicked', async () => {
    const wrapper = mount(SheetManual, { props: { projection: mageProjection() } })
    await wrapper.find('[data-testid="sheet-bookmark-spells"]').trigger('click')
    expect(wrapper.emitted('update:activePage')?.[0]).toEqual(['spells'])
  })

  it('moves focus and emits update:activePage on ArrowRight', async () => {
    const wrapper = mount(SheetManual, {
      props: { projection: mageProjection() },
      attachTo: document.body,
    })
    const overview = wrapper.find('[data-testid="sheet-bookmark-overview"]').element as HTMLElement
    overview.focus()
    overview.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true }))
    await nextTick()
    expect(wrapper.emitted('update:activePage')?.[0]).toEqual(['features'])
    expect(document.activeElement).toBe(wrapper.find('[data-testid="sheet-bookmark-features"]').element)
    wrapper.unmount()
  })

  it('omits the spells bookmark for a projection without a spells section', () => {
    const wrapper = mount(SheetManual, { props: { projection: fighterProjection() } })
    expect(wrapper.find('[data-testid="sheet-bookmark-spells"]').exists()).toBe(false)
    expect(wrapper.findAll('[role="tab"]')).toHaveLength(4)
  })

  it('renders the empty state without bookmarks for an empty projection', () => {
    const { t } = useAppLocale()
    const wrapper = mount(SheetManual, { props: { projection: { sections: [] } } })
    expect(wrapper.find('[data-testid="sheet-empty"]').text()).toBe(t('workbenchSheet.empty'))
    expect(wrapper.findAll('[role="tab"]')).toHaveLength(0)
    expect(wrapper.find('[data-testid="sheet-page-live"]').text()).toBe('')
  })

  it('places identity, abilities and skills on the overview grid', () => {
    const wrapper = mount(SheetManual, { props: { projection: mageProjection() } })
    const overview = wrapper.find('[data-page="overview"]')
    expect(overview.find('[data-testid="sheet-section-identity"]').exists()).toBe(true)
    expect(overview.find('[data-testid="sheet-section-abilities"]').exists()).toBe(true)
    expect(overview.find('[data-testid="sheet-section-skills"]').exists()).toBe(true)
    expect(overview.find('[data-testid="sheet-section-spells"]').exists()).toBe(false)
  })

  it('renders the spells section on the spells page', () => {
    const wrapper = mount(SheetManual, { props: { projection: mageProjection(), activePage: 'spells' } })
    const page = wrapper.find('[data-page="spells"]')
    expect(page.find('[data-testid="sheet-section-spells"]').exists()).toBe(true)
    expect(page.find('[data-testid="sheet-entry-spell:fire_bolt"]').text()).toContain('Fire Bolt')
  })

  it('shows the unavailable reason on an unavailable spells page', () => {
    const wrapper = mount(SheetManual, {
      props: { projection: unavailableSpellsProjection(), activePage: 'spells' },
    })
    expect(wrapper.find('[data-testid="sheet-unavailable"]').text()).toBe('This class cannot cast spells.')
  })

  it('announces page changes through a polite live region without moving focus', async () => {
    const { t } = useAppLocale()
    const outside = document.createElement('button')
    outside.type = 'button'
    document.body.appendChild(outside)
    outside.focus()
    const wrapper = mount(SheetManual, {
      props: { projection: mageProjection() },
      attachTo: document.body,
    })
    expect(wrapper.find('[data-testid="sheet-page-live"]').text()).toBe('')
    expect(wrapper.find('[data-testid="sheet-page-live"]').attributes('aria-live')).toBe('polite')

    await wrapper.setProps({ activePage: 'spells' })
    await nextTick()
    expect(wrapper.find('[data-testid="sheet-page-live"]').text()).toBe(
      t('workbenchSheet.pageAnnounced', { page: t('workbenchPages.spells') }),
    )
    expect(document.activeElement).toBe(outside)
    wrapper.unmount()
    outside.remove()
  })

  it('hides unchanged sections in onlyChanges mode and re-emits entry clicks', async () => {
    const wrapper = mount(SheetManual, {
      props: { projection: mageProjection(), diff: mageDiff(), onlyChanges: true },
    })
    expect(wrapper.find('[data-testid="sheet-section-features"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="sheet-section-identity"]').exists()).toBe(true)
    await wrapper.find('[data-testid="sheet-entry-name"]').trigger('click')
    expect(wrapper.emitted('select-entry')?.[0]?.[0]).toMatchObject({ id: 'name', label: 'Name' })
  })
})

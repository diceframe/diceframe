import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import SheetSection from '../components/SheetSection.vue'
import { useAppLocale } from '@/lib/i18n'
import {
  mageDiff,
  mageProjection,
  unavailableSpellsProjection,
} from './fixtures'
import type { SheetSection as SheetSectionModel } from '../types.gen'

function sectionOf(predicate: (section: SheetSectionModel) => boolean): SheetSectionModel {
  const found = mageProjection().sections.find(predicate)
  if (!found) throw new Error('missing fixture section')
  return found
}

describe('SheetSection', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders the title and count summary when there are counted slots', async () => {
    const { t } = useAppLocale()
    const wrapper = mount(SheetSection, {
      props: { section: sectionOf((row) => row.id === 'identity') },
    })
    const root = wrapper.find('[data-testid="sheet-section-identity"]')
    expect(root.exists()).toBe(true)
    expect(root.text()).toContain('Identity')
    expect(wrapper.find('[data-testid="sheet-section-counts"]').text()).toBe(
      t('workbenchSheet.counts', { filled: 2, empty: 1 }),
    )

    const zero = mount(SheetSection, {
      props: {
        section: { id: 'bare', kind: 'identity', title: 'Bare', counts: { filled: 0, empty: 0 } },
      },
    })
    expect(zero.find('[data-testid="sheet-section-counts"]').exists()).toBe(false)
  })

  it('renders entry label, value and non-empty detail', () => {
    const wrapper = mount(SheetSection, {
      props: { section: sectionOf((row) => row.id === 'skills') },
    })
    const entry = wrapper.find('[data-testid="sheet-entry-skill:arcana"]')
    expect(entry.text()).toContain('Arcana')
    expect(entry.text()).toContain('Proficient')
    expect(entry.find('[data-testid="sheet-entry-detail"]').text()).toBe('+2')

    const identity = mount(SheetSection, {
      props: { section: sectionOf((row) => row.id === 'identity') },
    })
    expect(identity.find('[data-testid="sheet-entry-name"] [data-testid="sheet-entry-detail"]').exists()).toBe(false)
  })

  it('shows the automation badge only for entries that declare a level', () => {
    const { t } = useAppLocale()
    const wrapper = mount(SheetSection, {
      props: { section: sectionOf((row) => row.id === 'spells') },
    })
    const cast = wrapper.find('[data-testid="sheet-entry-spell:fire_bolt"]')
    expect(cast.find('[data-testid="sheet-entry-automation"]').text()).toBe(
      t('workbenchAutomation.deterministic'),
    )
    const identity = mount(SheetSection, {
      props: { section: sectionOf((row) => row.id === 'identity') },
    })
    expect(identity.find('[data-testid="sheet-entry-name"] [data-testid="sheet-entry-automation"]').exists()).toBe(false)
  })

  it('renders empty slots as buttons that emit select-slot', async () => {
    const section = sectionOf((row) => row.id === 'skills')
    const wrapper = mount(SheetSection, { props: { section } })
    const slots = wrapper.findAll('[data-testid="sheet-empty-slot"]')
    expect(slots).toHaveLength(1)
    expect(slots[0]!.text()).toContain('Add a skill')
    await slots[0]!.trigger('click')
    expect(wrapper.emitted('select-slot')?.[0]?.[0]).toEqual(section.empty_slots?.[0])
  })

  it('shows the unavailable reason from the first non-empty slot reason', () => {
    const section = unavailableSpellsProjection().sections.find((row) => row.kind === 'spells')!
    const wrapper = mount(SheetSection, { props: { section } })
    expect(wrapper.find('[data-testid="sheet-unavailable"]').text()).toBe('This class cannot cast spells.')

    const bare = mount(SheetSection, {
      props: { section: { ...section, empty_slots: [{ id: 'x', label: 'Spells', reason: '  ' }] } },
    })
    expect(bare.find('[data-testid="sheet-unavailable"]').text()).toBe(
      useAppLocale().t('workbenchSheet.unavailable'),
    )
  })

  it('filters entries to the diff and hides sections without changes when onlyChanges is set', () => {
    const wrapper = mount(SheetSection, {
      props: { section: sectionOf((row) => row.id === 'spells'), diff: mageDiff(), onlyChanges: true },
    })
    expect(wrapper.find('[data-testid="sheet-entry-spell:shield"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="sheet-entry-spell:fire_bolt"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="sheet-empty-slot"]').exists()).toBe(false)

    const unchanged = mount(SheetSection, {
      props: { section: sectionOf((row) => row.id === 'features'), diff: mageDiff(), onlyChanges: true },
    })
    expect(unchanged.find('[data-testid="sheet-section-features"]').exists()).toBe(false)
  })

  it('marks added, changed (before → after) and removed entries', () => {
    const { t } = useAppLocale()
    const added = mount(SheetSection, {
      props: { section: sectionOf((row) => row.id === 'spells'), diff: mageDiff() },
    })
    expect(added.find('[data-testid="sheet-entry-spell:shield"] [data-testid="sheet-entry-diff"]').text()).toContain(
      t('workbenchSheet.diffAdded'),
    )

    const changed = mount(SheetSection, {
      props: { section: sectionOf((row) => row.id === 'identity'), diff: mageDiff() },
    })
    const changedDiff = changed.find('[data-testid="sheet-entry-name"] [data-testid="sheet-entry-diff"]').text()
    expect(changedDiff).toContain(t('workbenchSheet.diffChanged'))
    expect(changedDiff).toContain('Mira')
    expect(changedDiff).toContain('Mira Vale')

    const removed = mount(SheetSection, {
      props: { section: sectionOf((row) => row.id === 'equipment'), diff: mageDiff() },
    })
    const ghost = removed.find('[data-testid="sheet-entry-equipment:old"]')
    expect(ghost.exists()).toBe(true)
    expect(ghost.text()).toContain('Old Pack')
    expect(ghost.find('[data-testid="sheet-entry-diff"]').text()).toContain(t('workbenchSheet.diffRemoved'))
  })
})

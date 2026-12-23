import { nextTick } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import WorkbenchLayout from '../components/WorkbenchLayout.vue'
import { useAppLocale } from '@/lib/i18n'
import { harness } from './helpers'
import { abilityErrorIssue, mageDiff, mageProjection } from './fixtures'
import { seenStorageKey } from '../storage'
import { featRequirement, hpRequirement, spellRequirement } from './advancementFixtures'
import type { CharacterSheetProjection, Evaluation, Requirement } from '../types.gen'

function layoutRequirements(): Requirement[] {
  const spells = spellRequirement()
  spells.options = (spells.options ?? []).map((option) => (
    option.ref === 'spell:fire_bolt'
      ? { ...option, description: 'Hurl a mote of fire at a creature or object within range.' }
      : option
  ))
  return [hpRequirement(), spells, featRequirement()]
}

interface LayoutOptions {
  evalOver?: Partial<Evaluation>
  planRequirements?: Requirement[]
  initialDraft?: Record<string, unknown>
  projection?: CharacterSheetProjection | null
  compact?: boolean
  showWorkshop?: boolean
  actionsSlot?: string
  legacySeen?: boolean
}

async function mountLayout(options: LayoutOptions = {}) {
  const h = harness({
    mode: 'advancement',
    target: { kind: 'card', card_id: 'card-1' },
    targetLevel: 2,
    planRequirements: options.planRequirements ?? layoutRequirements(),
    initialDraft: options.initialDraft,
    evalOver: {
      sheet: mageProjection(),
      issues: [],
      readiness: 'incomplete',
      ability_status: 'not_applicable',
      ...(options.evalOver ?? {}),
    },
  })
  if (options.legacySeen) h.storage.data.set(seenStorageKey('card-1'), '1')
  await h.store.open()
  const wrapper = mount(WorkbenchLayout, {
    props: {
      workbench: h.store,
      projection: options.projection,
      compact: options.compact,
      showWorkshop: options.showWorkshop,
    },
    slots: options.actionsSlot
      ? { actions: `<button type="button" data-testid="commit-action">${options.actionsSlot}</button>` }
      : undefined,
    attachTo: document.body,
  })
  return { h, wrapper }
}

describe('WorkbenchLayout', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('switches depth from the topbar without clearing existing overrides', async () => {
    const { h, wrapper } = await mountLayout()
    h.store.toggleOverride('class_spell_choices', true)
    await nextTick()
    const tabs = wrapper.findAll('[data-testid="workbench-depth"] [role="tab"]')
    expect(tabs).toHaveLength(2)
    await tabs[1]!.trigger('mousedown', { button: 0 })
    await nextTick()
    expect(h.store.ui.value.depth).toBe('full')
    expect(h.store.ui.value.overrides.class_spell_choices).toBe(true)
    wrapper.unmount()
  })

  it('renders the topbar, workspace and sheet columns plus the readiness badge', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountLayout()
    expect(wrapper.find('[data-testid="workbench-topbar"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="workbench-workspace"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="sheet-manual"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="req-block-hp_method"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="workbench-readiness"]').text()).toBe(
      t('workbenchWorkspace.incompleteReadiness', { count: 0 }),
    )
    wrapper.unmount()

    const ready = await mountLayout({ evalOver: { readiness: 'ready' } })
    expect(ready.wrapper.find('[data-testid="workbench-ready"]').text()).toBe(t('workbenchWorkspace.ready'))
    ready.wrapper.unmount()
  })

  it('keeps keyboard focus on the bookmark after switching pages with the arrow keys', async () => {
    const { wrapper } = await mountLayout()
    const overview = wrapper.find('[data-testid="sheet-bookmark-overview"]').element as HTMLElement
    overview.focus()
    overview.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true }))
    await flushPromises()
    const features = wrapper.find('[data-testid="sheet-bookmark-features"]')
    expect(features.attributes('aria-selected')).toBe('true')
    expect(document.activeElement).toBe(features.element)
    wrapper.unmount()
  })

  it('clears a page new badge after viewing it and persists the seen pages', async () => {
    const { h, wrapper } = await mountLayout({ evalOver: { diff: mageDiff() } })
    await flushPromises()
    expect(wrapper.find('[data-testid="sheet-bookmark-spells"] [data-testid="sheet-bookmark-new"]').exists()).toBe(true)
    await wrapper.find('[data-testid="sheet-bookmark-spells"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="sheet-bookmark-spells"] [data-testid="sheet-bookmark-new"]').exists()).toBe(false)
    const saved = JSON.parse(h.storage.data.get(seenStorageKey('card-1'))!)
    expect(saved).toMatchObject({ schema_version: 1, revision: 'rev1:new' })
    expect(saved.pages).toEqual(['spells'])
    wrapper.unmount()
  })

  it('migrates legacy seen markers to the current revision so later revisions show new badges', async () => {
    const { h, wrapper } = await mountLayout({ evalOver: { diff: mageDiff() }, legacySeen: true })
    await flushPromises()
    const migrated = JSON.parse(h.storage.data.get(seenStorageKey('card-1'))!)
    expect(migrated).toMatchObject({ schema_version: 1, revision: 'rev1:new' })
    expect(migrated.pages).toHaveLength(5)
    expect(wrapper.find('[data-testid="sheet-bookmark-spells"] [data-testid="sheet-bookmark-new"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows the sheet empty state when the projection has no sections', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountLayout({ evalOver: { sheet: { sections: [] } } })
    expect(wrapper.find('[data-testid="sheet-empty"]').text()).toBe(t('workbenchSheet.empty'))
    wrapper.unmount()
  })

  it('maps issue counts onto the bookmark badges', async () => {
    const { t } = useAppLocale()
    const { wrapper } = await mountLayout({
      evalOver: {
        issues: [
          abilityErrorIssue,
          { code: 'option_unavailable', severity: 'warning', requirement_id: 'class_spell_choices' },
        ],
      },
    })
    expect(wrapper.find('[data-testid="sheet-bookmark-overview"] [data-testid="sheet-bookmark-issue"]').text()).toBe(
      t('workbenchSheet.bookmarkIssue', { count: 1 }),
    )
    expect(wrapper.find('[data-testid="sheet-bookmark-spells"] [data-testid="sheet-bookmark-issue"]').text()).toBe(
      t('workbenchSheet.bookmarkIssue', { count: 1 }),
    )
    wrapper.unmount()
  })

  it('shows lastError with dismiss and requiresReload with a reload action', async () => {
    const { t } = useAppLocale()
    const { h, wrapper } = await mountLayout()
    h.store.lastError.value = {
      code: 'stale_revision',
      httpStatus: 409,
      issues: [],
      contractVersion: 1,
      message: 'stale',
    }
    await nextTick()
    expect(wrapper.find('[data-testid="workbench-banner-error"]').text()).toBe(t('workbenchErrors.stale_revision'))
    await wrapper.find('[data-testid="workbench-dismiss-error"]').trigger('click')
    expect(h.store.lastError.value).toBeNull()
    await nextTick()
    expect(wrapper.find('[data-testid="workbench-banner-error"]').exists()).toBe(false)

    const plansBefore = h.planCalls.length
    h.store.requiresReload.value = true
    await nextTick()
    expect(wrapper.find('[data-testid="workbench-reload-required"]').text()).toBe(
      t('workbenchWorkspace.reloadRequired'),
    )
    await wrapper.find('[data-testid="workbench-reload"]').trigger('click')
    await flushPromises()
    await flushPromises()
    expect(h.planCalls.length).toBe(plansBefore + 1)
    expect(h.store.requiresReload.value).toBe(false)
    wrapper.unmount()
  })

  it('announces pending, stale and failed evaluation states and retries evaluation', async () => {
    const { t } = useAppLocale()
    const { h, wrapper } = await mountLayout()
    h.store.evaluationStatus.value = 'pending'
    await nextTick()
    expect(wrapper.find('[data-testid="workbench-evaluating"]').text()).toBe(t('workbenchWorkspace.evaluating'))

    h.store.evaluationStatus.value = 'stale'
    await nextTick()
    expect(wrapper.find('[data-testid="workbench-evaluating"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="workbench-stale"]').text()).toBe(t('workbenchSheet.staleHint'))

    h.store.evaluationStatus.value = 'error'
    await nextTick()
    expect(wrapper.find('[data-testid="workbench-evaluating-failed"]').text()).toBe(
      t('workbenchWorkspace.evaluatingFailed'),
    )
    const evalCalls = h.evalCalls.length
    await wrapper.find('[data-testid="workbench-retry-evaluate"]').trigger('click')
    await flushPromises()
    await flushPromises()
    expect(h.evalCalls.length).toBe(evalCalls + 1)
    wrapper.unmount()
  })

  it('flips the sheet page when a bookmark is clicked', async () => {
    const { h, wrapper } = await mountLayout()
    await wrapper.find('[data-testid="sheet-bookmark-spells"]').trigger('click')
    expect(h.store.ui.value.page).toBe('spells')
    await nextTick()
    expect(wrapper.find('[data-page="spells"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('expands, flips and focuses the requirement referenced by an empty slot', async () => {
    const projection = mageProjection()
    const identity = projection.sections[0]!
    identity.empty_slots = [
      { id: 'slot-target', label: 'Pick a cantrip', requirement_id: 'class_spell_choices' },
      { id: 'slot-unknown', label: 'Mystery slot', requirement_id: 'background_choice' },
    ]
    const { h, wrapper } = await mountLayout({ evalOver: { sheet: projection } })
    const slots = wrapper.findAll('[data-testid="sheet-section-identity"] [data-testid="sheet-empty-slot"]')
    expect(slots).toHaveLength(2)

    await slots[1]!.trigger('click')
    await flushPromises()
    expect(h.store.ui.value.page).toBe('overview')
    expect(h.store.ui.value.overrides.class_spell_choices).toBeUndefined()

    await slots[0]!.trigger('click')
    await flushPromises()
    await nextTick()
    await nextTick()
    expect(h.store.ui.value.page).toBe('spells')
    expect(h.store.ui.value.overrides.class_spell_choices).toBe(true)
    expect(document.activeElement).toBe(wrapper.find('[data-requirement-id="class_spell_choices"]').element)
    expect(wrapper.find('[data-testid="option-spell:fire_bolt"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('opens the detail drawer for a sheet entry and for an inspected option', async () => {
    const { t } = useAppLocale()
    const entry = await mountLayout()
    await entry.wrapper.find('[data-testid="sheet-entry-name"]').trigger('click')
    await flushPromises()
    const entryDrawer = document.querySelector('[data-testid="detail-drawer"]')
    expect(entryDrawer).not.toBeNull()
    expect(entryDrawer!.textContent).toContain('Mira')
    expect(document.body.textContent).toContain(t('workbenchDrawer.title'))
    entry.wrapper.unmount()

    const option = await mountLayout()
    await option.wrapper.find('[data-testid="option-inspect-spell:fire_bolt"]').trigger('click')
    await flushPromises()
    const optionDrawer = document.querySelector('[data-testid="detail-drawer"]')
    expect(optionDrawer).not.toBeNull()
    expect(document.body.textContent).toContain('Fire Bolt')
    expect(optionDrawer!.textContent).toContain('Hurl a mote of fire')
    option.wrapper.unmount()
  })

  it('renders the actions slot and switches to a compact single-column layout', async () => {
    const { wrapper } = await mountLayout({ actionsSlot: 'Commit', compact: true })
    expect(wrapper.find('[data-testid="workbench-topbar"] [data-testid="commit-action"]').text()).toBe('Commit')
    expect(wrapper.find('[data-testid="workbench-layout"]').attributes('data-compact')).toBe('true')
    expect(wrapper.find('[data-testid="sheet-manual"]').attributes('data-compact')).toBe('true')
    expect(wrapper.find('[data-testid="workbench-layout"]').html()).toContain('grid-cols-1')
    wrapper.unmount()

    const regular = await mountLayout({ showWorkshop: true })
    expect(regular.wrapper.find('[data-testid="workbench-layout"]').attributes('data-compact')).toBe('false')
    expect(regular.wrapper.findAll('[data-testid="workbench-depth"] [role="tab"]')).toHaveLength(3)
    regular.wrapper.unmount()
  })
})

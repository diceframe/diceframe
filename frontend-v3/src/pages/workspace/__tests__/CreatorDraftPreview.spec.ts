import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import type { CreatorDraftViewsResponse } from '@/features/views/types'

const creatorDraftViews = vi.hoisted(() => vi.fn())
const moduleViews = vi.hoisted(() => vi.fn())
const gameViews = vi.hoisted(() => vi.fn())
const submitIntent = vi.hoisted(() => vi.fn())

vi.mock('@/features/views/api', () => ({
  viewsApi: { creatorDraftViews, moduleViews, gameViews },
}))

vi.mock('@/features/rulesets/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/features/rulesets/api')>()
  return {
    ...actual,
    rulesetsApi: { ...actual.rulesetsApi, submitIntent },
  }
})

import CreatorDraftPreviewPanel from '../studio/CreatorDraftPreviewPanel.vue'

enableAutoUnmount(afterEach)

function relicProjection(charges: number, title = '遗物', revision = 1): CreatorDraftViewsResponse {
  return {
    ok: true,
    project_id: 'proj-1',
    revision,
    digest: `sha256:rev${revision}`,
    module_id: 'views-demo',
    viewer_role: 'owner',
    language: 'zh-CN',
    has_views: true,
    selected_target: { target_kind: 'pack:views-demo:relic', target_id: 'sun_relic' },
    records: [
      { target_kind: 'pack:views-demo:relic', kind: 'relic', record_id: 'sun_relic', title: 'Sun Relic', source_path: 'content/relics/sun_relic.json' },
      { target_kind: 'pack:views-demo:relic', kind: 'relic', record_id: 'moon_relic', title: 'Moon Relic', source_path: 'content/relics/moon_relic.json' },
    ],
    surfaces: [
      {
        surface: 'compendium_entry',
        view_id: 'demo.relic_entry',
        target: { kind: 'pack:views-demo:relic' },
        root: {
          component: 'card',
          title,
          badge: 'rare',
          children: [
            { component: 'text', text: 'Sun Relic' },
            { component: 'meter', label: '充能', value: charges, min: 0, max: 3 },
            {
              component: 'button',
              label: '检视',
              action: { type: 'intent', name: 'inspect', arguments: { target: 'sun_relic' } },
            },
          ],
        },
        diagnostics: [],
      },
    ],
    diagnostics: [],
    errors: [],
    package_check_status: 'passed',
  }
}

describe('CreatorDraftPreviewPanel (W04-W05)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'zh-CN'
    creatorDraftViews.mockReset()
    moduleViews.mockReset()
    gameViews.mockReset()
    submitIntent.mockReset()
  })

  it('renders saved revision 2/3 -> 1/3 -> 2/3, never submits actions, and shows unsaved warning without auto-saving', async () => {
    creatorDraftViews
      .mockResolvedValueOnce(relicProjection(2, '遗物', 1))
      .mockResolvedValueOnce(relicProjection(1, '遗物', 2))
      .mockResolvedValueOnce(relicProjection(2, '遗物', 3))

    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: { projectId: 'proj-1', savedRevision: 1, isDirty: true, open: true },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    expect(creatorDraftViews).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="creator-draft-preview-unsaved-alert"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('2 / 3')
    expect(wrapper.text()).toContain('v1')

    // Clicking button inside preview card only shows hint toast and submits zero game intents.
    const surfaceButtons = wrapper.find('[data-testid="creator-draft-preview-surfaces"]').findAll('button')
    expect(surfaceButtons.length).toBeGreaterThan(0)
    await surfaceButtons[0]!.trigger('click')
    expect(submitIntent).not.toHaveBeenCalled()
    expect(useToastStore().items.some(item => item.text === i18n.global.t('views.previewActionHint'))).toBe(true)

    // Saved revision moves to 2 (manual save or AI approved write) and clears dirty flag
    await wrapper.setProps({ savedRevision: 2, isDirty: false })
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-draft-preview-unsaved-alert"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('1 / 3')
    expect(wrapper.text()).toContain('v2')

    // Undo bumps revision to 3 -> restores 2/3
    await wrapper.setProps({ savedRevision: 3 })
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('2 / 3')
    expect(moduleViews).not.toHaveBeenCalled()
    expect(gameViews).not.toHaveBeenCalled()
  })

  it('ignores stale out-of-order responses and updates display labels on locale switch', async () => {
    let resolveSlow!: (val: CreatorDraftViewsResponse) => void
    creatorDraftViews
      .mockImplementationOnce(() => new Promise<CreatorDraftViewsResponse>(r => { resolveSlow = r }))
      .mockResolvedValueOnce(relicProjection(1, '遗物', 2))
      .mockResolvedValueOnce(relicProjection(1, 'Relic', 2))

    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: { projectId: 'proj-1', savedRevision: 1, isDirty: false, open: true },
      global: { plugins: [i18n] },
    })
    await nextTick()

    // Newer revision resolves first
    await wrapper.setProps({ savedRevision: 2 })
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('1 / 3')

    // Late rev=1 response arrives after rev=2: must be discarded
    resolveSlow(relicProjection(2, '旧标题', 1))
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('1 / 3')
    expect(wrapper.text()).not.toContain('旧标题')

    // Locale switch re-projects display text without altering charge count
    i18n.global.locale.value = 'en'
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('Relic')
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('1 / 3')
  })

  it('clears previous surfaces on failure, renders diagnostics, and distinguishes unchecked host status and plain summary', async () => {
    creatorDraftViews
      .mockResolvedValueOnce(relicProjection(2, '遗物', 1))
      .mockResolvedValueOnce({
        ok: false,
        project_id: 'proj-1',
        revision: 2,
        has_views: true,
        records: [],
        surfaces: [],
        diagnostics: [{ code: 'view_target_missing', detail: 'pack:views-demo:relic:ghost' }],
        errors: ['pack:views-demo:relic:ghost'],
        package_check_status: 'unchecked',
      })
      .mockResolvedValueOnce({
        ok: true,
        project_id: 'proj-2',
        revision: 1,
        has_views: false,
        records: [],
        surfaces: [],
        diagnostics: [],
        errors: [],
        package_check_status: 'unchecked',
        preview: { id: 'plain', name: 'Plain Pack', description: 'Just summary', resource_counts: { content: 1 } },
      })

    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: { projectId: 'proj-1', savedRevision: 1, isDirty: false, open: true },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').exists()).toBe(true)

    // Failure clears prior successful surfaces and shows error diagnostics + unchecked badge
    await wrapper.setProps({ savedRevision: 2 })
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="creator-draft-preview-error"]').text()).toContain('view_target_missing')
    expect(wrapper.find('[data-testid="creator-draft-preview-host-check"]').text()).toBe(
      i18n.global.t('creatorDraftPreviewHostCheckUnchecked'),
    )

    // Switching to plain project without views renders project summary cleanly
    await wrapper.setProps({ projectId: 'proj-2', savedRevision: 1 })
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-draft-preview-summary"]').text()).toContain('Plain Pack')
    expect(wrapper.find('[data-testid="creator-draft-preview-summary"]').text()).toContain('Just summary')
  })

  it('recovers cleanly when the previously selected record is deleted in a newer revision', async () => {
    const moonOnly = relicProjection(1, '遗物', 2)
    moonOnly.selected_target = { target_kind: 'pack:views-demo:relic', target_id: 'moon_relic' }
    moonOnly.records = [
      { target_kind: 'pack:views-demo:relic', kind: 'relic', record_id: 'moon_relic', title: 'Moon Relic' },
    ]
    creatorDraftViews
      .mockResolvedValueOnce(relicProjection(2, '遗物', 1))
      .mockResolvedValueOnce({
        ok: false,
        project_id: 'proj-1',
        revision: 2,
        has_views: true,
        records: [
          { target_kind: 'pack:views-demo:relic', kind: 'relic', record_id: 'moon_relic', title: 'Moon Relic' },
        ],
        surfaces: [],
        diagnostics: [{ code: 'view_target_missing', detail: 'pack:views-demo:relic:sun_relic' }],
        errors: ['pack:views-demo:relic:sun_relic'],
        package_check_status: 'passed',
      })
      .mockResolvedValueOnce(moonOnly)

    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: { projectId: 'proj-1', savedRevision: 1, isDirty: false, open: true },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    // New revision deletes sun_relic -> shows error and recovery button instead of deadlocking
    await wrapper.setProps({ savedRevision: 2 })
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-draft-preview-error"]').exists()).toBe(true)
    const resetBtn = wrapper.find('[data-testid="creator-draft-preview-reset-record"]')
    expect(resetBtn.exists()).toBe(true)

    await resetBtn.trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('1 / 3')
  })

  it('auto-selects matching record when activeFilePath points to a custom record file', async () => {
    const moonCard = relicProjection(1, '遗物', 1)
    moonCard.selected_target = { target_kind: 'pack:views-demo:relic', target_id: 'moon_relic' }
    creatorDraftViews
      .mockResolvedValueOnce(relicProjection(2, '遗物', 1))
      .mockResolvedValueOnce(moonCard)

    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: {
        projectId: 'proj-1',
        savedRevision: 1,
        isDirty: false,
        open: true,
        activeFilePath: 'content/relics/moon_relic.json',
      },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    expect(creatorDraftViews).toHaveBeenLastCalledWith(
      'proj-1',
      expect.objectContaining({
        targetKind: 'pack:views-demo:relic',
        targetId: 'moon_relic',
      }),
      expect.any(Object),
    )
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('1 / 3')
  })

  it('follows a file switch while closed and preserves a manual selection if the file stays open', async () => {
    const moonCard = relicProjection(1, 'Moon Relic')
    moonCard.selected_target = { target_kind: 'pack:views-demo:relic', target_id: 'moon_relic' }
    creatorDraftViews.mockImplementation((_projectId, { targetId }) =>
      Promise.resolve(targetId === 'moon_relic' ? moonCard : relicProjection(2, 'Sun Relic')),
    )

    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: { projectId: 'proj-1', savedRevision: 1, isDirty: false, open: true, activeFilePath: 'content/relics/sun_relic.json' },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    const card = () => wrapper.get('[data-testid="creator-draft-preview-surfaces"]').text()
    expect(card()).toContain('2 / 3')

    await wrapper.setProps({ open: false })
    await wrapper.setProps({ activeFilePath: 'content/relics/moon_relic.json' })
    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(creatorDraftViews.mock.lastCall?.[1]).toMatchObject({ targetKind: 'pack:views-demo:relic', targetId: 'moon_relic' })
    expect(card()).toContain('Moon Relic')
    expect(card()).toContain('1 / 3')

    await wrapper.get<HTMLSelectElement>('[data-testid="creator-draft-preview-record-select"]').setValue('pack:views-demo:relic\u0000sun_relic')
    await flushPromises()
    await wrapper.setProps({ open: false })
    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(creatorDraftViews.mock.lastCall?.[1]).toMatchObject({ targetKind: 'pack:views-demo:relic', targetId: 'sun_relic' })
    expect(card()).toContain('2 / 3')
  })

  it.each([
    { activeFilePath: 'content/relics/sun_relic.json', otherFirst: true },
    { activeFilePath: 'content/relics/renamed.json', otherFirst: false },
  ])('selects a record by its source path with shared IDs ($activeFilePath)', async ({ activeFilePath, otherFirst }) => {
    const relic = { target_kind: 'pack:views-demo:relic', kind: 'relic', record_id: 'sun_relic', title: 'Relic', source_path: activeFilePath }
    const other = { target_kind: 'pack:views-demo:other', kind: 'other', record_id: 'sun_relic', title: 'Other', source_path: 'content/other/sun_relic.json' }
    const records = otherFirst ? [other, relic] : [relic, other]
    const relicCard = { ...relicProjection(2, 'Relic'), records }
    const otherCard = {
      ...relicProjection(1, 'Other'), records,
      selected_target: { target_kind: other.target_kind, target_id: other.record_id },
    }
    creatorDraftViews.mockImplementation((_projectId, { targetKind }) =>
      Promise.resolve(targetKind === relic.target_kind ? relicCard : otherCard),
    )

    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: { projectId: 'proj-1', savedRevision: 1, isDirty: false, open: true, activeFilePath },
      global: { plugins: [i18n] },
    })
    await flushPromises()
    expect(creatorDraftViews.mock.lastCall?.[1]).toMatchObject({ targetKind: relic.target_kind, targetId: relic.record_id })
    expect(wrapper.get('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('2 / 3')
  })

  it('lets the user resolve a source path shared by two record types', async () => {
    const response = relicProjection(2)
    const sourcePath = 'content/relics/sun_relic.json'
    response.records!.push({ target_kind: 'pack:views-demo:other', kind: 'other', record_id: 'sun_relic', title: 'Other', source_path: sourcePath })
    creatorDraftViews.mockResolvedValue(response)
    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: { projectId: 'proj-1', savedRevision: 1, isDirty: false, open: true, activeFilePath: sourcePath },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    const select = wrapper.get<HTMLSelectElement>('[data-testid="creator-draft-preview-record-select"]')
    expect(select.element.value).toBe('')
    expect(wrapper.text()).toContain(i18n.global.t('creatorDraftPreviewSelectRecord'))
    expect(wrapper.find('[data-testid="creator-draft-preview-surfaces"]').exists()).toBe(false)
    await select.setValue('pack:views-demo:relic\u0000sun_relic')
    await flushPromises()
    expect(creatorDraftViews.mock.lastCall?.[1]).toMatchObject({ targetKind: 'pack:views-demo:relic', targetId: 'sun_relic' })
    expect(wrapper.get('[data-testid="creator-draft-preview-surfaces"]').text()).toContain('2 / 3')
  })

  it('does not re-fetch on activeFilePath match when preview response fails', async () => {
    creatorDraftViews.mockResolvedValue({
      ok: false,
      project_id: 'proj-1',
      revision: 1,
      has_views: true,
      records: [
        { target_kind: 'pack:views-demo:relic', kind: 'relic', record_id: 'sun_relic', title: 'Sun Relic', source_path: 'content/relics/sun_relic.json' },
      ],
      surfaces: [],
      diagnostics: [{ code: 'view_template_invalid', detail: 'bad template' }],
      errors: ['bad template'],
      package_check_status: 'unchecked',
    })

    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: {
        projectId: 'proj-1',
        savedRevision: 1,
        isDirty: false,
        open: true,
        activeFilePath: 'content/relics/sun_relic.json',
      },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    expect(creatorDraftViews).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="creator-draft-preview-error"]').text()).toContain('view_template_invalid')
  })

  it('does not re-fetch or render record selector when has_views is false even with custom records', async () => {
    creatorDraftViews.mockResolvedValue({
      ok: true,
      project_id: 'proj-1',
      revision: 1,
      has_views: false,
      records: [
        { target_kind: 'pack:views-demo:relic', kind: 'relic', record_id: 'sun_relic', title: 'Sun Relic', source_path: 'content/relics/sun_relic.json' },
      ],
      surfaces: [],
      diagnostics: [],
      errors: [],
      package_check_status: 'passed',
      preview: { id: 'custom-no-views', name: 'Custom Pack', description: 'Records only', resource_counts: { content: 1 } },
    })

    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: {
        projectId: 'proj-1',
        savedRevision: 1,
        isDirty: false,
        open: true,
        activeFilePath: 'content/relics/sun_relic.json',
      },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    expect(creatorDraftViews).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="creator-draft-preview-record-select"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="creator-draft-preview-summary"]').text()).toContain('Custom Pack')
  })

  it('aborts in-flight preview request on unmount', async () => {
    let capturedSignal: AbortSignal | undefined
    creatorDraftViews.mockImplementation((_projectId, _params, opts?: { signal?: AbortSignal }) => {
      capturedSignal = opts?.signal
      return new Promise<CreatorDraftViewsResponse>(() => {})
    })

    const wrapper = mount(CreatorDraftPreviewPanel, {
      props: { projectId: 'proj-1', savedRevision: 1, isDirty: false, open: true },
      global: { plugins: [i18n] },
    })
    await nextTick()

    expect(capturedSignal).toBeDefined()
    expect(capturedSignal?.aborted).toBe(false)

    wrapper.unmount()
    expect(capturedSignal?.aborted).toBe(true)
  })
})

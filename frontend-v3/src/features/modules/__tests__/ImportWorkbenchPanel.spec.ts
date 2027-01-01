import { useImportWorkbench } from '@/composables/useImportWorkbench'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import { downloadResponse } from '@/lib/browser'
import { i18n } from '@/lib/i18n'
import type { WorkbenchDraft, WorkbenchProfileDescriptor } from '../api'
import { workbenchApi } from '../api'
import ImportWorkbenchPanel from '../ImportWorkbenchPanel.vue'

vi.mock('@/lib/browser', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/browser')>()
  return {
    ...actual,
    downloadResponse: vi.fn().mockResolvedValue(undefined),
  }
})

const RUNTIME = 'ext:synthetic-adventure'
const DRAFT_ID = 'a'.repeat(32)

const descriptor: WorkbenchProfileDescriptor = {
  runtime: RUNTIME,
  profile: 'tactical',
  plan_versions: [2, 3],
  label: 'Synthetic Tactical',
  description: 'Non-D&D profile descriptor',
  status: 'current',
  sections: [
    { section_id: 'story', title: 'Story Section', fields: ['story', 'module'] },
    { section_id: 'rules', title: 'Rule Knobs', fields: ['custom_rules', 'rows'] },
  ],
}

function basePlan(): Record<string, unknown> {
  return {
    plan_version: 2,
    runtime: RUNTIME,
    profile: 'tactical',
    module: { plugin_id: 'mod-a', version: '0.1.0', name: 'Module Alpha' },
    story: { title: 'Harbor Intro' },
    custom_rules: { difficulty: 'normal' },
    rows: [1, 2],
  }
}

function makeDraft(overrides: Partial<WorkbenchDraft> = {}): WorkbenchDraft {
  return {
    draft_id: DRAFT_ID,
    runtime: RUNTIME,
    profile: 'tactical',
    plan_version: 2,
    status: 'draft',
    created_at: '2027-01-01T00:00:00Z',
    updated_at: '2027-01-01T00:00:00Z',
    revision: 1,
    interrupted: false,
    base_digest: 'sha256:' + '1'.repeat(64),
    review_plan_digest: '',
    review: { ok: true, blockers: 0, warnings: 0, stage: 'validate', codes: [] },
    issues: [],
    package: null,
    install: null,
    report: null,
    plan: basePlan(),
    ...overrides,
  }
}

function router() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/modules', component: { template: '<div />' } },
    ],
  })
}

function mountPanel(pollIntervalMs = 15) {
  const pinia = createPinia()
  setActivePinia(pinia)
  return mount(ImportWorkbenchPanel, {
    props: { pollIntervalMs },
    global: { plugins: [i18n, pinia, router()] },
  })
}

function buttonByText(wrapper: ReturnType<typeof mount>, text: string) {
  return wrapper.findAll('button').find(button => button.text().includes(text))
}

describe('ImportWorkbenchPanel', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
    window.localStorage.clear()
    vi.spyOn(workbenchApi, 'profiles').mockResolvedValue({ ok: true, profiles: [descriptor] })
    vi.spyOn(workbenchApi, 'drafts').mockResolvedValue({ ok: true, drafts: [] })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('ignores an earlier selection that completes after the current draft', async () => {
    let workbench!: ReturnType<typeof useImportWorkbench>
    const wrapper = mount({
      setup() {
        workbench = useImportWorkbench()
        return () => null
      },
    }, { global: { plugins: [i18n, createPinia()] } })
    let release!: () => void
    const pending = new Promise<void>(resolve => { release = resolve })
    vi.spyOn(workbenchApi, 'draft').mockImplementation(async id => {
      if (id === 'a') await pending
      return { ok: true as const, draft: makeDraft({ draft_id: id }) }
    })
    const first = workbench.selectDraft('a')
    await workbench.selectDraft('b')
    release()
    await first
    wrapper.unmount()
    expect(workbench.activeDraft.value?.draft_id).toBe('b')
  })

  it('renders descriptor sections and patches only edited fields with base_digest', async () => {
    const initial = makeDraft()
    const patched = makeDraft({
      revision: 2,
      base_digest: 'sha256:' + '2'.repeat(64),
      status: 'needs_fix',
      review: { ok: false, blockers: 1, warnings: 0, stage: 'validate', codes: ['title_short'] },
      issues: [{ code: 'title_short', severity: 'blocker', path: 'story.title', message: 'SecretNodeHint' }],
      plan: { ...basePlan(), story: { title: 'Hi' } },
    })
    vi.spyOn(workbenchApi, 'createFromTemplate').mockResolvedValue({ ok: true, draft: initial })
    const draftSpy = vi.spyOn(workbenchApi, 'draft').mockResolvedValue({ ok: true, draft: initial })
    const patchSpy = vi.spyOn(workbenchApi, 'patch').mockResolvedValue({ ok: true, draft: patched })

    const wrapper = mountPanel()
    await flushPromises()

    const createButton = buttonByText(wrapper, 'Create from template')!
    expect(createButton).toBeTruthy()
    await createButton.trigger('click')
    await flushPromises()

    expect(workbenchApi.createFromTemplate).toHaveBeenCalledWith({
      runtime: RUNTIME, profile: 'tactical', version: 2,
    })
    expect(draftSpy).toHaveBeenCalledWith(DRAFT_ID)
    expect(wrapper.text()).toContain('Story Section')
    expect(wrapper.text()).toContain('Rule Knobs')
    expect(wrapper.text()).toContain('Module Alpha')

    const titleInput = wrapper.findAll('input').find(input => (input.element as HTMLInputElement).value === 'Harbor Intro')!
    expect(titleInput).toBeTruthy()
    await titleInput.setValue('Hi')
    await buttonByText(wrapper, 'Save section changes')!.trigger('click')
    await flushPromises()

    expect(patchSpy).toHaveBeenCalledWith(DRAFT_ID, {
      base_digest: initial.base_digest,
      ops: [{ op: 'set', path: ['story', 'title'], value: 'Hi' }],
    })
    expect(wrapper.text()).toContain('title_short')
    expect(wrapper.text()).toContain('Needs fix')
    // Validator free-text messages (may contain source names) are not rendered raw.
    expect(wrapper.text()).not.toContain('SecretNodeHint')
  })

  it('validates JSON fields client-side and uploads plan.json files', async () => {
    const initial = makeDraft()
    vi.spyOn(workbenchApi, 'createFromPlanFile').mockResolvedValue({ ok: true, draft: initial })
    vi.spyOn(workbenchApi, 'draft').mockResolvedValue({ ok: true, draft: initial })
    const patchSpy = vi.spyOn(workbenchApi, 'patch')

    const wrapper = mountPanel()
    await flushPromises()

    const file = new File([JSON.stringify(basePlan())], 'plan.json', { type: 'application/json' })
    wrapper.findComponent(DfFilePicker).vm.$emit('update:file', file)
    await wrapper.vm.$nextTick()
    await buttonByText(wrapper, 'Upload and edit draft')!.trigger('click')
    await flushPromises()

    expect(workbenchApi.createFromPlanFile).toHaveBeenCalledWith(file)
    expect(wrapper.text()).toContain('Module Alpha')

    // Switch to the Rule Knobs section containing the array JSON editor.
    const rulesTab = wrapper.findAll('[role="tab"]').find(tab => tab.text().includes('Rule Knobs'))!
    await rulesTab.trigger('mousedown')
    await rulesTab.trigger('click')
    await wrapper.vm.$nextTick()
    await flushPromises()

    const textarea = wrapper.findAll('textarea').find(area => area.element.value.replace(/\s+/g, '') === '[1,2]')!
    expect(textarea).toBeTruthy()
    await textarea.setValue('{broken')
    await buttonByText(wrapper, 'Save section changes')!.trigger('click')
    await flushPromises()

    expect(patchSpy).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Enter a valid JSON value')
  })

  it('polls reviewing drafts to ready and supports package download and install', async () => {
    const initial = makeDraft()
    const reviewing = makeDraft({ status: 'reviewing', revision: 2 })
    const ready = makeDraft({
      status: 'ready',
      revision: 3,
      review_plan_digest: initial.base_digest,
      review: { ok: true, blockers: 0, warnings: 1, stage: 'done', codes: [] },
      package: { filename: 'mod-a-0.1.0.dfplugin', bytes: 100, sha256: 'abc', plugin_id: 'mod-a', version: '0.1.0' },
      report: { module: { title: 'Module Alpha', version: '0.1.0' }, doctor: { ok: true, warnings: 1 } },
    })
    const installedDraft: WorkbenchDraft = {
      ...ready,
      install: { ok: true, at: '2027-01-01T00:01:00Z', plugin_id: 'mod-a', overwrite: false },
    }

    vi.spyOn(workbenchApi, 'createFromTemplate').mockResolvedValue({ ok: true, draft: initial })
    vi.spyOn(workbenchApi, 'review').mockResolvedValue({ ok: true, draft: reviewing })
    const draftSpy = vi.spyOn(workbenchApi, 'draft')
      .mockResolvedValueOnce({ ok: true, draft: initial })
      .mockResolvedValue({ ok: true, draft: ready })
    const blobSpy = vi.spyOn(workbenchApi, 'packageBlob').mockResolvedValue(
      new Response(new Blob(['zip']), { status: 200 }),
    )
    const installSpy = vi.spyOn(workbenchApi, 'install').mockResolvedValue({ ok: true, draft: installedDraft })

    const wrapper = mountPanel(10)
    await flushPromises()
    await buttonByText(wrapper, 'Create from template')!.trigger('click')
    await flushPromises()

    const installBefore = buttonByText(wrapper, 'Install content pack')!
    expect(installBefore.attributes('disabled')).toBeDefined()

    await buttonByText(wrapper, 'Review and build')!.trigger('click')
    await vi.waitFor(() => {
      expect(wrapper.text()).toContain('Review report summary')
    }, { timeout: 2000 })

    expect(installBefore.attributes('disabled')).toBeUndefined()
    expect(draftSpy.mock.calls.length).toBeGreaterThanOrEqual(2)

    await buttonByText(wrapper, 'Download package')!.trigger('click')
    await flushPromises()
    expect(blobSpy).toHaveBeenCalledWith(DRAFT_ID)
    expect(downloadResponse).toHaveBeenCalledWith(expect.any(Response), 'mod-a-0.1.0.dfplugin')

    await buttonByText(wrapper, 'Install content pack')!.trigger('click')
    await flushPromises()
    expect(installSpy).toHaveBeenCalledWith(DRAFT_ID, { overwrite: false, base_digest: initial.base_digest })
    expect(wrapper.text()).toContain('Installed')
  })

  it('shows interrupted review recovery notice for restored drafts', async () => {
    const interrupted = makeDraft({ interrupted: true })
    vi.spyOn(workbenchApi, 'drafts').mockResolvedValue({ ok: true, drafts: [interrupted] })
    vi.spyOn(workbenchApi, 'draft').mockResolvedValue({ ok: true, draft: interrupted })

    const wrapper = mountPanel()
    await flushPromises()

    expect(wrapper.text()).toContain('Previous review was interrupted')
    expect(wrapper.text()).toContain('Module Alpha')
  })
})

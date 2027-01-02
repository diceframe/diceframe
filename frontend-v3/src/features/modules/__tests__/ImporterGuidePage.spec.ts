import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import { i18n } from '@/lib/i18n'
import ImporterGuidePage from '../ImporterGuidePage.vue'
import { importerApi, modulesFeatureApi, type ImporterJob } from '../api'

function router() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/modules', component: { template: '<div />' } },
      { path: '/modules/import', component: { template: '<div />' } },
    ],
  })
}

function mountPage() {
  const pinia = createPinia()
  setActivePinia(pinia)
  return mount(ImporterGuidePage, {
    global: { plugins: [i18n, pinia, router()] },
  })
}

function baseJob(overrides: Partial<ImporterJob>): ImporterJob {
  return {
    job_id: 'a'.repeat(32),
    status: 'queued',
    stage: 'queued',
    created_at: '',
    updated_at: '',
    blockers: 0,
    warnings: 0,
    codes: [],
    issues: [],
    report: null,
    package: null,
    error_code: '',
    message: '',
    ...overrides,
  }
}

function buttonByText(wrapper: ReturnType<typeof mount>, text: string) {
  return wrapper.findAll('button').find(button => button.text().includes(text))
}

describe('ImporterGuidePage', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('shows fixable issues without rendering spoiler text and copies the JSON for the assistant', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    const issues = [{
      code: 'gate_not_discriminating',
      severity: 'blocker',
      path: 'adventure.nodes[1].transitions[0]',
      message: 'Secret Node Name leaks here',
      fix: 'use set_fact',
    }]
    const needsFix = baseJob({
      status: 'needs_fix', stage: 'doctor', blockers: 1, codes: ['gate_not_discriminating'], issues,
    })
    vi.spyOn(importerApi, 'submitPlan').mockResolvedValue({ ok: true, job: baseJob({ status: 'running', stage: 'doctor' }) })
    vi.spyOn(importerApi, 'job').mockResolvedValue({ ok: true, job: needsFix })

    const wrapper = mountPage()
    wrapper.findComponent(DfFilePicker).vm.$emit('update:file', new File(['{}'], 'plan.json', { type: 'application/json' }))
    await wrapper.vm.$nextTick()
    const submit = buttonByText(wrapper, 'Validate and generate')
    expect(submit).toBeTruthy()
    await submit!.trigger('click')
    await flushPromises()
    await flushPromises()

    const text = wrapper.text()
    expect(text).toContain('plan.json needs changes')
    expect(text).toContain('gate_not_discriminating')
    expect(text).not.toContain('Secret Node Name')
    expect(text).not.toContain('adventure.nodes[1]')

    const copy = buttonByText(wrapper, 'Copy issues for the assistant')
    expect(copy).toBeTruthy()
    await copy!.trigger('click')
    expect(writeText).toHaveBeenCalledWith(JSON.stringify(issues, null, 2))
  })

  it('previews and installs the generated package after a successful job', async () => {
    const succeeded = baseJob({
      status: 'succeeded',
      stage: 'done',
      warnings: 1,
      report: {
        module: { title: 'Demo Isle', version: '0.1.0' },
        counts: { nodes: 4, encounters: 2, monsters: 2, npcs: 1, book_entries: 1 },
        doctor: {
          ok: true, blockers: 0, warnings: 1, warning_codes: ['description_over_budget'],
          smoke: { ok: true, combat_encounters: 2, combat_settled: 2 },
        },
        known_limitations: ['No maps'],
      },
      package: { filename: 'demo-isle-0.1.0.dfplugin', bytes: 10, sha256: 'x', plugin_id: 'demo-isle', version: '0.1.0' },
    })
    vi.spyOn(importerApi, 'submitPlan').mockResolvedValue({ ok: true, job: baseJob({ status: 'running', stage: 'building' }) })
    vi.spyOn(importerApi, 'job').mockResolvedValue({ ok: true, job: succeeded })
    vi.spyOn(importerApi, 'packageBlob').mockResolvedValue(new Response(new Blob(['zip']), { status: 200 }))
    const preview = vi.spyOn(modulesFeatureApi, 'previewImport').mockResolvedValue({ ok: true, blockers: [], warnings: [] })
    const install = vi.spyOn(modulesFeatureApi, 'importPackage').mockResolvedValue({ ok: true, id: 'demo-isle', name: 'Demo Isle', enabled: true })
    const enable = vi.spyOn(modulesFeatureApi, 'enable').mockResolvedValue({ ok: true })

    const wrapper = mountPage()
    wrapper.findComponent(DfFilePicker).vm.$emit('update:file', new File(['{}'], 'plan.json', { type: 'application/json' }))
    await wrapper.vm.$nextTick()
    await buttonByText(wrapper, 'Validate and generate')!.trigger('click')
    await flushPromises()
    await flushPromises()

    expect(wrapper.text()).toContain('Content pack is ready')
    expect(wrapper.text()).toContain('2/2 combat smoke run(s) settled')

    await buttonByText(wrapper, 'Preview and install')!.trigger('click')
    await flushPromises()
    expect(preview).toHaveBeenCalledTimes(1)
    expect(install).not.toHaveBeenCalled()

    const confirm = buttonByText(wrapper, 'Confirm install')
    expect(confirm).toBeTruthy()
    await confirm!.trigger('click')
    await flushPromises()
    expect(install).toHaveBeenCalledTimes(1)
    expect(enable).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Content pack installed')
  })

  it('distinguishes one-shot import, persistent drafts, Creator Studio projects, and isolated playtest snapshots', () => {
    const wrapper = mountPage()
    expect(wrapper.find('[data-testid="importer-open-creator"]').exists()).toBe(true)
    const legend = wrapper.find('[data-testid="importer-lifecycle-legend"]')
    expect(legend.exists()).toBe(true)
    expect(legend.text()).toContain('Creator Studio')
    expect(legend.text()).toContain('read-only snapshots')
  })
})

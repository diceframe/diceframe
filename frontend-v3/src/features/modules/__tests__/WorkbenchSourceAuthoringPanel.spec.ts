import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, provide, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { ApiError } from '@/api/apiError'
import { i18n } from '@/lib/i18n'
import { useWorkbenchSourceAuthoring } from '@/composables/useWorkbenchSourceAuthoring'
import { workbenchApi, type WorkbenchBatchPreview, type WorkbenchDraft, type WorkbenchSourceAuthoringDescriptor } from '../api'
import { SOURCE_AUTHORING_KEY } from '../sourceAuthoringContext'
import WorkbenchSourceAuthoringPanel from '../WorkbenchSourceAuthoringPanel.vue'
import WorkbenchBatchRefsPanel from '../WorkbenchBatchRefsPanel.vue'

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return {
    ...actual,
    workbenchApi: {
      createBlankAuthored: vi.fn(),
      patch: vi.fn(),
      previewSourceRefs: vi.fn(),
      applySourceRefs: vi.fn(),
      updateActorView: vi.fn(),
    },
  }
})

const DRAFT_ID = 'a'.repeat(32)
const descriptor: WorkbenchSourceAuthoringDescriptor = {
  provenance: {
    kinds: ['authored', 'extracted', 'adapted'], keys: ['kind', 'revision', 'relation'],
    evidence_keys: ['source_sha256', 'page', 'block_id', 'char_start', 'char_end', 'quote_sha256'],
    max_evidence_per_block: 16,
  },
  sections: { keys: ['section_id', 'title', 'parent_ref', 'order', 'resolution'], resolutions: ['compile'], max_records: 512 },
  blocks: { keys: ['block_id'], max_text_chars: 1200, max_title_chars: 120 },
  references: {
    entry_keys: ['ref', 'role', 'conditions', 'usage_hint'],
    roles: ['narration', 'gm_guidance', 'resolution', 'reference'],
    prefixes: ['source_block:', 'source_section:'], max_per_node: 16,
    usage_hint_required_roles: ['reference'], sensitive_roles: ['narration', 'resolution'],
  },
  actor_view: { knowledge_key: 'knowledge_refs', dialogue_key: 'dialogue_refs', keys: ['knowledge_refs', 'dialogue_refs'], max_refs: 16, allowed_on: ['npc_entities'] },
  batch: { operations: ['upsert', 'remove'], identity: ['ref', 'role'], max_changed_nodes: 100, max_target_nodes: 512, sensitive_roles: ['narration', 'resolution'], default_chapter_spread: false },
  shared_references: { status: 'pending-r1-6', resolution: 'adventure-local-only' },
}

function plan(): Record<string, unknown> {
  return {
    source_library: {
      sections: [{ section_id: 'ch1', title: 'Chapter One', order: 1 }],
      blocks: [{ block_id: 'opening', name: 'Opening', section_ref: 'source_section:ch1', order: 1, text: 'Original.', provenance: { kind: 'authored', revision: 1 } }],
    },
    adventure: {
      nodes: Array.from({ length: 10 }, (_, index) => ({ id: `n${index.toString().padStart(2, '0')}`, chapter_id: 'ch1' })),
      objectives: [{ id: 'o_shared', name: 'Shared', node_ids: Array.from({ length: 10 }, (_, index) => `n${index.toString().padStart(2, '0')}`) }],
      milestones: [],
      npc_entities: [{
        npc_id: 'keeper', name: 'Keeper',
        source_refs: [{ ref: 'source_block:opening', role: 'gm_guidance' }],
        actor_view: { knowledge_refs: ['source_block:opening'], dialogue_refs: [] },
      }],
    },
  }
}

function draft(overrides: Partial<WorkbenchDraft> = {}): WorkbenchDraft {
  return {
    draft_id: DRAFT_ID, runtime: 'core:dnd2024', profile: 'tactical', plan_version: 2,
    status: 'draft', created_at: '2027-01-02T00:00:00Z', updated_at: '2027-01-02T00:00:00Z',
    revision: 1, interrupted: false, base_digest: 'sha256:' + '1'.repeat(64),
    review_plan_digest: '', review: null, issues: [], package: null, install: null,
    report: null, plan: plan(), ...overrides,
  }
}

function preview(overrides: Partial<WorkbenchBatchPreview> = {}): WorkbenchBatchPreview {
  return {
    ok: true, has_changes: true, changed_node_count: 2,
    candidate_digest: 'sha256:' + '2'.repeat(64),
    base_digest: 'sha256:' + '1'.repeat(64), current_digest: 'sha256:' + '1'.repeat(64),
    base_digest_matched: true, operation: 'upsert',
    entry: { ref: 'source_block:opening', role: 'reference', usage_hint: 'Read' },
    target_node_ids: ['n00', 'n01'], reference: { ref: 'source_block:opening', name: 'Opening', section_path: 'Chapter One' },
    diff: [
      { node_id: 'n00', chapter_id: 'ch1', scene_ref: '', status: 'insert', before: [], after: [], entry: null, previous: null },
      { node_id: 'n01', chapter_id: 'ch1', scene_ref: '', status: 'update', before: [], after: [], entry: null, previous: null },
    ],
    excluded_targets: [{ node_id: 'n09', reasons: ['objective'], has_entry: false, chapter_id: 'ch1', scene_ref: '' }],
    affected_chapters: ['ch1'], affected_scenes: [], issues: [],
    ...overrides,
  }
}

let currentAuthoring: ReturnType<typeof useWorkbenchSourceAuthoring> | null = null

function makeHarness(component: typeof WorkbenchSourceAuthoringPanel | typeof WorkbenchBatchRefsPanel) {
return defineComponent({
  name: 'SourceAuthoringHarness',
  setup() {
    const activeDraft = ref<WorkbenchDraft>(draft())
    const reload = vi.fn(async (_draftId: string) => {
      activeDraft.value = draft({ base_digest: 'sha256:' + '3'.repeat(64) })
    })
    const authoring = useWorkbenchSourceAuthoring(activeDraft, (updated) => {
      activeDraft.value = updated
    }, reload)
    currentAuthoring = authoring
    provide(SOURCE_AUTHORING_KEY, authoring)
    return () => h(component, {
      plan: activeDraft.value.plan || {},
      descriptor,
      disabled: false,
    })
  },
})
}
const PanelHarness = makeHarness(WorkbenchSourceAuthoringPanel)
const BatchHarness = makeHarness(WorkbenchBatchRefsPanel)

function clickLabel(wrapper: ReturnType<typeof mount>, key: string) {
  const label = String(i18n.global.t(key))
  const btn = wrapper.findAll('button').find(item => item.text().includes(label))
  if (!btn) throw new Error(`button not found: ${label}`)
  void btn.trigger('pointerdown')
  return btn.trigger('click')
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

describe('WorkbenchSourceAuthoringPanel', () => {
  it('renders blank authored form, shared contract notice and source library', () => {
    const wrapper = mount(PanelHarness)
    expect(wrapper.text()).toContain(String(i18n.global.t('importWorkbenchSharedPending')))
    expect(wrapper.text()).toContain(String(i18n.global.t('importWorkbenchBlankTitle')))
    expect(wrapper.text()).toContain('opening')
  })

  it('previews batch differences and confirms when preview has changes', async () => {
    vi.mocked(workbenchApi.previewSourceRefs).mockResolvedValue({ ok: true, preview: preview() })
    vi.mocked(workbenchApi.applySourceRefs).mockResolvedValue({ ok: true, draft: draft({ revision: 2 }) })
    const wrapper = mount(BatchHarness)
    if (!currentAuthoring) throw new Error('missing authoring')
    currentAuthoring.entryRole.value = 'reference'
    await wrapper.find('input[placeholder*="source_block"]').setValue('source_block:opening')
    await flushPromises()
    await clickLabel(wrapper, 'importWorkbenchBatchPreview')
    await flushPromises()
    expect(workbenchApi.previewSourceRefs).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain(String(i18n.global.t('importWorkbenchBatchInsert')))
    expect(wrapper.text()).toContain(String(i18n.global.t('importWorkbenchBatchUpdate')))
    expect(wrapper.text()).toContain(String(i18n.global.t('importWorkbenchBatchExcluded', { ids: 'n09' })))
    await clickLabel(wrapper, 'importWorkbenchBatchConfirm')
    await flushPromises()
    expect(workbenchApi.applySourceRefs).toHaveBeenCalledTimes(1)
  })

  it('invalidates a preview when the selected targets change', async () => {
    vi.mocked(workbenchApi.previewSourceRefs).mockResolvedValue({ ok: true, preview: preview() })
    const wrapper = mount(BatchHarness)
    if (!currentAuthoring) throw new Error('missing authoring')
    currentAuthoring.entryRole.value = 'reference'
    await wrapper.find('input[placeholder*="source_block"]').setValue('source_block:opening')
    await flushPromises()
    await clickLabel(wrapper, 'importWorkbenchBatchPreview')
    await flushPromises()
    expect(currentAuthoring.canApplyBatch.value).toBe(true)
    currentAuthoring.selectedNodeIds.value = ['n09']
    expect(currentAuthoring.canApplyBatch.value).toBe(false)
    expect(await currentAuthoring.applyBatch()).toBe(false)
    expect(workbenchApi.applySourceRefs).not.toHaveBeenCalled()
  })

  it('re-previews after a 409 conflict instead of applying stale changes', async () => {
    vi.mocked(workbenchApi.previewSourceRefs)
      .mockResolvedValueOnce({ ok: true, preview: preview() })
      .mockResolvedValueOnce({ ok: false, preview: preview({ ok: false, base_digest_matched: false, issues: [{ code: 'batch_base_digest_mismatch', severity: 'blocker', path: 'base_digest', message: 'stale' }] }) })
    vi.mocked(workbenchApi.applySourceRefs).mockRejectedValue(new ApiError('stale', 409, 'base_digest_mismatch'))
    const wrapper = mount(BatchHarness)
    if (!currentAuthoring) throw new Error('missing authoring')
    currentAuthoring.entryRole.value = 'reference'
    await wrapper.find('input[placeholder*="source_block"]').setValue('source_block:opening')
    await flushPromises()
    await clickLabel(wrapper, 'importWorkbenchBatchPreview')
    await flushPromises()
    await clickLabel(wrapper, 'importWorkbenchBatchConfirm')
    await flushPromises()
    expect(workbenchApi.applySourceRefs).toHaveBeenCalledTimes(1)
    expect(workbenchApi.previewSourceRefs).toHaveBeenCalledTimes(2)
  })

  it('shows actor-view leakage warnings without auto-adding refs', async () => {
    vi.mocked(workbenchApi.updateActorView).mockResolvedValue({ ok: true, draft: draft({ revision: 2 }) })
    const wrapper = mount(BatchHarness)
    expect(wrapper.text()).toContain(String(i18n.global.t('importWorkbenchActorNoDialogueWarning')))
    expect(workbenchApi.updateActorView).not.toHaveBeenCalled()
    await clickLabel(wrapper, 'importWorkbenchActorSave')
    await flushPromises()
    expect(workbenchApi.updateActorView).toHaveBeenCalledWith(DRAFT_ID, expect.objectContaining({
      npc_id: 'keeper', knowledge_refs: ['source_block:opening'], dialogue_refs: [],
    }))
  })
})

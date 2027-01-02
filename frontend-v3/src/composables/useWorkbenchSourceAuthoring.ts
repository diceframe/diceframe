import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { ApiError, errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import {
  workbenchApi,
  type WorkbenchBatchBody,
  type WorkbenchBatchPreview,
  type WorkbenchDraft,
  type WorkbenchPatchOp,
} from '@/features/modules/api'

/**
 * Owns source-authoring mutation state and batch preview lifecycle.
 * The caller supplies the active draft and refresh callbacks so digest
 * ownership stays with the parent workbench composable. No timers are used.
 */
export function useWorkbenchSourceAuthoring(
  activeDraft: Ref<WorkbenchDraft | null>,
  onDraftUpdated: (draft: WorkbenchDraft) => void,
  onReloadDraft: (draftId: string) => Promise<void>,
) {
  const { t } = useAppLocale()
  const toast = useToastStore()

  const creatingBlank = ref(false)
  const savingPatch = ref(false)
  const savingActorView = ref(false)
  const previewing = ref(false)
  const applyingBatch = ref(false)

  const blankPluginId = ref('')
  const blankName = ref('')
  const blankText = ref('')

  const operation = ref<'upsert' | 'remove'>('upsert')
  const entryRef = ref('')
  const entryRole = ref('')
  const entryUsageHint = ref('')
  const selectedNodeIds = ref<string[]>([])
  const excludedNodeIds = ref<string[]>([])
  const preview = ref<WorkbenchBatchPreview | null>(null)

  const actorNpcId = ref('')
  const knowledgeRefs = ref<string[]>([])
  const dialogueRefs = ref<string[]>([])

  let disposed = false

  const canPreview = computed(() => Boolean(
    activeDraft.value
    && selectedNodeIds.value.length
    && entryRef.value.trim()
    && entryRole.value.trim()
    && !previewing.value
    && !applyingBatch.value
    && activeDraft.value.status !== 'reviewing',
  ))
  const canApplyBatch = computed(() => Boolean(
    preview.value
    && preview.value.ok
    && preview.value.has_changes
    && preview.value.base_digest_matched
    && !previewing.value
    && !applyingBatch.value
    && activeDraft.value?.status !== 'reviewing',
  ))

  function resetPreview() {
    preview.value = null
  }

  async function recoverAfterConflict(draftId: string, rePreview = false) {
    try {
      await onReloadDraft(draftId)
      if (rePreview && !disposed) await previewBatch()
    } catch {
      // The original conflict toast remains visible.
    }
  }

  async function createBlankAuthored() {
    if (creatingBlank.value) return false
    creatingBlank.value = true
    try {
      const payload: Record<string, unknown> = { text: blankText.value || 'The story begins.' }
      if (blankPluginId.value.trim()) payload.plugin_id = blankPluginId.value.trim()
      if (blankName.value.trim()) payload.name = blankName.value.trim()
      const res = await workbenchApi.createBlankAuthored(payload)
      if (!disposed) onDraftUpdated(res.draft)
      toast.success(t('importWorkbenchBlankCreated'))
      return true
    } catch (err) {
      toast.error(errorMessage(err))
      return false
    } finally {
      creatingBlank.value = false
    }
  }

  async function applyOps(ops: WorkbenchPatchOp[]) {
    const current = activeDraft.value
    if (!current || !ops.length || savingPatch.value || current.status === 'reviewing') return false
    savingPatch.value = true
    try {
      const res = await workbenchApi.patch(current.draft_id, {
        base_digest: current.base_digest,
        ops,
      })
      if (!disposed) {
        onDraftUpdated(res.draft)
        resetPreview()
      }
      toast.success(t('importWorkbenchPatchSaved'))
      return true
    } catch (err) {
      toast.error(errorMessage(err))
      if (err instanceof ApiError && err.status === 409) await recoverAfterConflict(current.draft_id)
      return false
    } finally {
      savingPatch.value = false
    }
  }

  function batchBody(baseDigest: string): WorkbenchBatchBody {
    const entry: WorkbenchBatchBody['entry'] = {
      ref: entryRef.value.trim(),
      role: entryRole.value.trim(),
    }
    if (entryRole.value.trim() === 'reference' || entryUsageHint.value.trim()) {
      entry.usage_hint = entryUsageHint.value.trim()
    }
    return {
      base_digest: baseDigest,
      target_node_ids: [...selectedNodeIds.value],
      operation: operation.value,
      entry,
    }
  }

  const previewKey = computed(() => JSON.stringify([
    activeDraft.value?.draft_id, batchBody(activeDraft.value?.base_digest ?? ''), excludedNodeIds.value,
  ]))
  let generation = 0
  watch(previewKey, () => {
    generation++
    resetPreview()
  }, { flush: 'sync' })

  async function previewBatch() {
    const current = activeDraft.value
    if (!current || !canPreview.value) return false
    const requestGeneration = generation
    previewing.value = true
    try {
      const res = await workbenchApi.previewSourceRefs(current.draft_id, batchBody(current.base_digest))
      if (disposed || requestGeneration !== generation) return false
      preview.value = res.preview
      return Boolean(res.preview)
    } catch (err) {
      if (disposed || requestGeneration !== generation) return false
      toast.error(errorMessage(err))
      if (err instanceof ApiError && err.status === 409) await recoverAfterConflict(current.draft_id)
      return false
    } finally {
      previewing.value = false
    }
  }

  async function applyBatch() {
    const current = activeDraft.value
    const currentPreview = preview.value
    if (!current || !currentPreview || !canApplyBatch.value) return false
    applyingBatch.value = true
    try {
      const res = await workbenchApi.applySourceRefs(
        current.draft_id,
        batchBody(currentPreview.base_digest || current.base_digest),
      )
      if (!disposed) {
        onDraftUpdated(res.draft)
        resetPreview()
      }
      toast.success(t('importWorkbenchBatchApplied'))
      return true
    } catch (err) {
      toast.error(errorMessage(err))
      applyingBatch.value = false
      if (err instanceof ApiError && err.status === 409) {
        resetPreview()
        await recoverAfterConflict(current.draft_id, true)
      }
      return false
    } finally {
      applyingBatch.value = false
    }
  }

  async function saveActorView() {
    const current = activeDraft.value
    if (!current || !actorNpcId.value || savingActorView.value || current.status === 'reviewing') return false
    savingActorView.value = true
    try {
      const res = await workbenchApi.updateActorView(current.draft_id, {
        base_digest: current.base_digest,
        npc_id: actorNpcId.value,
        knowledge_refs: [...knowledgeRefs.value],
        dialogue_refs: [...dialogueRefs.value],
      })
      if (!disposed) onDraftUpdated(res.draft)
      toast.success(t('importWorkbenchActorViewSaved'))
      return true
    } catch (err) {
      toast.error(errorMessage(err))
      if (err instanceof ApiError && err.status === 409) await recoverAfterConflict(current.draft_id)
      return false
    } finally {
      savingActorView.value = false
    }
  }

  onBeforeUnmount(() => {
    disposed = true
  })

  return {
    creatingBlank,
    savingPatch,
    savingActorView,
    previewing,
    applyingBatch,
    blankPluginId,
    blankName,
    blankText,
    operation,
    entryRef,
    entryRole,
    entryUsageHint,
    selectedNodeIds,
    excludedNodeIds,
    preview,
    actorNpcId,
    knowledgeRefs,
    dialogueRefs,
    canPreview,
    canApplyBatch,
    resetPreview,
    createBlankAuthored,
    applyOps,
    previewBatch,
    applyBatch,
    saveActorView,
  }
}

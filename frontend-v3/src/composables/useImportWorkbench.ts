import { computed, onBeforeUnmount, ref } from 'vue'
import { ApiError, errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import {
  workbenchApi,
  type WorkbenchDraft,
  type WorkbenchPatchOp,
  type WorkbenchProfileDescriptor,
} from '@/features/modules/api'

const LAST_DRAFT_STORAGE_KEY = 'df_import_workbench_last_draft'

function readLastDraftId(): string {
  try {
    return window.localStorage.getItem(LAST_DRAFT_STORAGE_KEY) || ''
  } catch {
    return ''
  }
}

function writeLastDraftId(draftId: string) {
  try {
    if (draftId) window.localStorage.setItem(LAST_DRAFT_STORAGE_KEY, draftId)
    else window.localStorage.removeItem(LAST_DRAFT_STORAGE_KEY)
  } catch {
    // Ignore storage-denied environments; server list still restores drafts.
  }
}

/**
 * Owns workbench draft state and the review polling timer.
 * All timer handles are released on unmount and before starting a new loop.
 */
export function useImportWorkbench(pollIntervalMs = 1000) {
  const { t } = useAppLocale()
  const toast = useToastStore()

  const profiles = ref<WorkbenchProfileDescriptor[]>([])
  const drafts = ref<WorkbenchDraft[]>([])
  const activeDraft = ref<WorkbenchDraft | null>(null)
  const initialLoading = ref(false)
  const loaded = ref(false)
  const initialError = ref('')
  const creating = ref(false)
  const patching = ref(false)
  const startingReview = ref(false)
  const installing = ref(false)

  let pollTimer: ReturnType<typeof setTimeout> | null = null
  let pollingDraftId = ''
  let selection = 0
  let disposed = false

  const isReviewing = computed(() => activeDraft.value?.status === 'reviewing')
  const busyAction = computed(() => creating.value || patching.value || startingReview.value || installing.value)

  function stopPolling() {
    if (pollTimer !== null) {
      clearTimeout(pollTimer)
      pollTimer = null
    }
    pollingDraftId = ''
  }

  function upsertDraftSummary(draft: WorkbenchDraft) {
    const index = drafts.value.findIndex(item => item.draft_id === draft.draft_id)
    const summary = { ...draft }
    delete summary.plan
    if (index >= 0) {
      drafts.value[index] = summary
    } else {
      drafts.value = [draft, ...drafts.value]
    }
  }

  function startPolling(draftId: string) {
    if (disposed || activeDraft.value?.draft_id !== draftId) return
    stopPolling()
    pollingDraftId = draftId
    const tick = async () => {
      if (pollingDraftId !== draftId) return
      try {
        const res = await workbenchApi.draft(draftId)
        if (pollingDraftId !== draftId) return
        upsertDraftSummary(res.draft)
        if (activeDraft.value?.draft_id === draftId) {
          activeDraft.value = res.draft
        }
        if (res.draft.status === 'reviewing') {
          pollTimer = setTimeout(() => { void tick() }, pollIntervalMs)
          return
        }
        stopPolling()
        if (res.draft.status === 'ready') toast.success(t('importWorkbenchReviewReady'))
        else toast.warning(t('importWorkbenchReviewNeedsFix'))
      } catch (err) {
        if (pollingDraftId !== draftId) return
        stopPolling()
        toast.error(errorMessage(err))
      }
    }
    pollTimer = setTimeout(() => { void tick() }, pollIntervalMs)
  }

  async function reloadServerDraft(draftId: string) {
    const res = await workbenchApi.draft(draftId)
    upsertDraftSummary(res.draft)
    if (activeDraft.value?.draft_id === draftId) activeDraft.value = res.draft
    if (res.draft.status === 'reviewing' && pollingDraftId !== draftId) startPolling(draftId)
  }

  async function selectDraft(draftId: string) {
    const request = ++selection
    stopPolling()
    try {
      const res = await workbenchApi.draft(draftId)
      if (disposed || selection !== request) return
      activeDraft.value = res.draft
      upsertDraftSummary(res.draft)
      writeLastDraftId(draftId)
      if (res.draft.status === 'reviewing') startPolling(draftId)
    } catch (err) {
      if (!disposed && request === selection) toast.error(errorMessage(err))
    }
  }

  async function refreshDrafts() {
    try {
      const res = await workbenchApi.drafts()
      drafts.value = res.drafts || []
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function loadInitial() {
    initialLoading.value = true
    initialError.value = ''
    try {
      const [profileRes, draftRes] = await Promise.all([workbenchApi.profiles(), workbenchApi.drafts()])
      profiles.value = profileRes.profiles || []
      drafts.value = draftRes.drafts || []
      loaded.value = true
      const lastId = readLastDraftId()
      const candidate = (lastId && drafts.value.find(item => item.draft_id === lastId)) || drafts.value[0]
      if (candidate) await selectDraft(candidate.draft_id)
    } catch (err) {
      initialError.value = errorMessage(err)
    } finally {
      initialLoading.value = false
    }
  }

  async function openAfterCreate(draft: WorkbenchDraft) {
    upsertDraftSummary(draft)
    await selectDraft(draft.draft_id)
    await refreshDrafts()
  }

  async function createTemplateDraft(input: { runtime: string; profile?: string; version?: number }) {
    if (creating.value) return false
    creating.value = true
    try {
      const res = await workbenchApi.createFromTemplate(input)
      await openAfterCreate(res.draft)
      toast.success(t('importWorkbenchDraftCreated'))
      return true
    } catch (err) {
      toast.error(errorMessage(err))
      return false
    } finally {
      creating.value = false
    }
  }

  async function createPlanDraft(file: File) {
    if (creating.value) return false
    creating.value = true
    try {
      const res = await workbenchApi.createFromPlanFile(file)
      await openAfterCreate(res.draft)
      toast.success(t('importWorkbenchDraftCreated'))
      return true
    } catch (err) {
      toast.error(errorMessage(err))
      return false
    } finally {
      creating.value = false
    }
  }

  async function applyOps(ops: WorkbenchPatchOp[]): Promise<boolean> {
    const current = activeDraft.value
    if (!current || !ops.length || patching.value || current.status === 'reviewing') return false
    patching.value = true
    try {
      const res = await workbenchApi.patch(current.draft_id, {
        base_digest: current.base_digest,
        ops,
      })
      upsertDraftSummary(res.draft)
      if (activeDraft.value?.draft_id === current.draft_id) activeDraft.value = res.draft
      toast.success(t('importWorkbenchPatchSaved'))
      return true
    } catch (err) {
      toast.error(errorMessage(err))
      if (err instanceof ApiError && err.status === 409) {
        try {
          await reloadServerDraft(current.draft_id)
        } catch {
          // Keep the error toast from the failed patch.
        }
      }
      return false
    } finally {
      patching.value = false
    }
  }

  async function startReview(runSmoke: boolean) {
    const current = activeDraft.value
    if (!current || startingReview.value || current.status === 'reviewing') return false
    startingReview.value = true
    try {
      const res = await workbenchApi.review(current.draft_id, {
        base_digest: current.base_digest,
        run_smoke: runSmoke,
      })
      upsertDraftSummary(res.draft)
      if (activeDraft.value?.draft_id === current.draft_id) activeDraft.value = res.draft
      if (res.draft.status === 'reviewing') startPolling(current.draft_id)
      return true
    } catch (err) {
      toast.error(errorMessage(err))
      return false
    } finally {
      startingReview.value = false
    }
  }

  async function installPackage(overwrite: boolean) {
    const current = activeDraft.value
    if (!current || installing.value || current.status !== 'ready' || !current.package) return false
    installing.value = true
    try {
      const res = await workbenchApi.install(current.draft_id, {
        overwrite,
        base_digest: current.base_digest,
      })
      upsertDraftSummary(res.draft)
      if (activeDraft.value?.draft_id === current.draft_id) activeDraft.value = res.draft
      toast.success(t('importWorkbenchInstalled'))
      return true
    } catch (err) {
      toast.error(errorMessage(err))
      try {
        await reloadServerDraft(current.draft_id)
      } catch {
        // Install error toast already shown.
      }
      return false
    } finally {
      installing.value = false
    }
  }

  onBeforeUnmount(() => {
    disposed = true
    stopPolling()
  })

  return {
    profiles,
    drafts,
    activeDraft,
    initialLoading,
    loaded,
    initialError,
    creating,
    patching,
    startingReview,
    installing,
    isReviewing,
    busyAction,
    loadInitial,
    refreshDrafts,
    selectDraft,
    createTemplateDraft,
    createPlanDraft,
    applyOps,
    startReview,
    installPackage,
  }
}

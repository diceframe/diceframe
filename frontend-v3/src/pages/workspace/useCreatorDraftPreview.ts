import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { errorMessage } from '@/api/client'
import { viewsApi } from '@/features/views/api'
import type {
  CreatorDraftPreviewRecord,
  CreatorDraftSummary,
  CreatorDraftViewsResponse,
  CreatorPackageCheckStatus,
  ViewDiagnostic,
  ViewSurfaceProjection,
} from '@/features/views/types'

export interface UseCreatorDraftPreviewOptions {
  projectId: Ref<string>
  savedRevision: Ref<number | undefined>
  language: Ref<string>
  active: Ref<boolean>
  activeFilePath?: Ref<string>
}

function fileStem(path: string): string {
  const seg = String(path || '').replace(/\\/g, '/').split('/').pop() || ''
  return seg.replace(/\.json$/i, '').trim()
}

export function encodeRecordKey(targetKind: string, recordId: string): string {
  return `${targetKind}\u0000${recordId}`
}

export function decodeRecordKey(key: string): { targetKind: string; targetId: string } {
  if (!key) return { targetKind: '', targetId: '' }
  const idx = key.indexOf('\u0000')
  if (idx < 0) return { targetKind: '', targetId: '' }
  return {
    targetKind: key.slice(0, idx),
    targetId: key.slice(idx + 1),
  }
}

export function useCreatorDraftPreview(opts: UseCreatorDraftPreviewOptions) {
  const loading = ref(false)
  const errorText = ref('')
  const response = ref<CreatorDraftViewsResponse | null>(null)
  const surfaces = ref<ViewSurfaceProjection[]>([])
  const records = ref<CreatorDraftPreviewRecord[]>([])
  const diagnostics = ref<ViewDiagnostic[]>([])
  const errors = ref<string[]>([])
  const selectedKey = ref('')

  let seq = 0
  let controller: AbortController | null = null

  function abortInFlight() {
    if (controller) {
      controller.abort()
      controller = null
    }
  }

  function clearProjectionState() {
    surfaces.value = []
    diagnostics.value = []
    errors.value = []
    errorText.value = ''
  }

  async function refresh() {
    const projectId = String(opts.projectId.value || '').trim()
    if (!opts.active.value || !projectId) {
      seq += 1
      abortInFlight()
      loading.value = false
      return
    }
    const current = ++seq
    abortInFlight()
    controller = new AbortController()
    const expectedRevision = opts.savedRevision.value
    const language = String(opts.language.value || '')
    const { targetKind, targetId } = decodeRecordKey(selectedKey.value)

    loading.value = true
    errorText.value = ''
    try {
      const res = await viewsApi.creatorDraftViews(
        projectId,
        {
          expectedRevision,
          targetKind: targetKind || undefined,
          targetId: targetId || undefined,
          language,
          viewerRole: 'owner',
        },
        { signal: controller.signal },
      )
      if (current !== seq || projectId !== String(opts.projectId.value || '').trim()) return

      response.value = res
      const nextRecords = Array.isArray(res.records) ? res.records : []
      records.value = nextRecords
      diagnostics.value = Array.isArray(res.diagnostics) ? res.diagnostics : []
      errors.value = Array.isArray(res.errors) ? res.errors : []

      if (res.ok === false) {
        surfaces.value = []
        errorText.value = String(res.error || errors.value[0] || '')
      } else {
        surfaces.value = Array.isArray(res.surfaces) ? res.surfaces : []
      }

      if (!selectedKey.value && opts.activeFilePath?.value) {
        const stem = fileStem(opts.activeFilePath.value)
        const matched = stem ? nextRecords.find(r => r.record_id === stem) : undefined
        if (matched) {
          const matchedKey = encodeRecordKey(matched.target_kind, matched.record_id)
          const resolvedKey = res.selected_target?.target_kind && res.selected_target?.target_id
            ? encodeRecordKey(res.selected_target.target_kind, res.selected_target.target_id)
            : ''
          selectedKey.value = matchedKey
          if (matchedKey !== resolvedKey) {
            void refresh()
            return
          }
        }
      }

      if (res.selected_target?.target_kind && res.selected_target?.target_id) {
        const resolvedKey = encodeRecordKey(res.selected_target.target_kind, res.selected_target.target_id)
        if (!selectedKey.value && nextRecords.some(r => encodeRecordKey(r.target_kind, r.record_id) === resolvedKey)) {
          selectedKey.value = resolvedKey
        }
      }
    } catch (err) {
      if (current !== seq) return
      if (err instanceof DOMException && err.name === 'AbortError') return
      response.value = null
      surfaces.value = []
      diagnostics.value = []
      errors.value = []
      errorText.value = errorMessage(err)
    } finally {
      if (current === seq) {
        loading.value = false
        controller = null
      }
    }
  }

  function selectRecord(nextKey: string) {
    if (selectedKey.value === nextKey) return
    selectedKey.value = nextKey
    void refresh()
  }

  function resetSelection() {
    selectedKey.value = ''
    void refresh()
  }

  watch(
    [
      () => opts.projectId.value,
      () => opts.active.value,
      () => opts.savedRevision.value,
      () => opts.language.value,
    ],
    ([projectId, active], oldValues) => {
      const prevProjectId = oldValues?.[0]
      if (prevProjectId !== undefined && projectId !== prevProjectId) {
        seq += 1
        abortInFlight()
        selectedKey.value = ''
        records.value = []
        response.value = null
        clearProjectionState()
      }
      if (active) void refresh()
    },
    { immediate: true },
  )

  if (opts.activeFilePath) {
    watch(
      () => opts.activeFilePath?.value || '',
      (path) => {
        if (!opts.active.value || !records.value.length) return
        const stem = fileStem(path)
        if (!stem) return
        const matched = records.value.find(r => r.record_id === stem)
        if (!matched) return
        const nextKey = encodeRecordKey(matched.target_kind, matched.record_id)
        if (nextKey !== selectedKey.value) {
          selectedKey.value = nextKey
          void refresh()
        }
      },
    )
  }

  onBeforeUnmount(() => {
    seq += 1
    abortInFlight()
  })

  const hasViews = computed(() => Boolean(response.value?.has_views))
  const summary = computed<CreatorDraftSummary | null>(() => response.value?.preview ?? null)
  const projectedRevision = computed<number | undefined>(() =>
    typeof response.value?.revision === 'number' ? response.value.revision : opts.savedRevision.value,
  )
  const packageCheckStatus = computed<CreatorPackageCheckStatus>(
    () => response.value?.package_check_status ?? 'unchecked',
  )
  const packageCheckErrors = computed<string[]>(() =>
    Array.isArray(response.value?.package_check?.errors)
      ? response.value!.package_check!.errors!.map(item => String(item))
      : [],
  )
  const selectedRecordMissing = computed(() => {
    if (!selectedKey.value) return false
    return !records.value.some(r => encodeRecordKey(r.target_kind, r.record_id) === selectedKey.value)
  })
  const isFailure = computed(() => Boolean(errorText.value) || response.value?.ok === false)

  return {
    loading,
    errorText,
    response,
    surfaces,
    records,
    diagnostics,
    errors,
    selectedKey,
    hasViews,
    summary,
    projectedRevision,
    packageCheckStatus,
    packageCheckErrors,
    selectedRecordMissing,
    isFailure,
    refresh,
    selectRecord,
    resetSelection,
  }
}

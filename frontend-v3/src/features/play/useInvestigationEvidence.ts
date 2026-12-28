import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { ApiError } from '@/api/apiError'
import type { PlayViewerQuery } from '@/api/modules/games'
import {
  investigationApi,
  type InvestigationItemView,
  type InvestigationSharePreview,
  type InvestigationShareRecipient,
} from '@/api/modules/investigation'

export function useInvestigationEvidence(options: {
  gameKey: Ref<string>
  activeUserId?: Ref<string | undefined>
  viewerQuery?: Ref<PlayViewerQuery | undefined>
  refreshVersion?: Ref<number | string | undefined>
}) {
  const items = ref<InvestigationItemView[]>([])
  const recipients = ref<InvestigationShareRecipient[]>([])
  const loading = ref(false)
  const selectedItemId = ref('')
  const noteDraft = ref('')
  const noteBusy = ref(false)
  const noteError = ref(false)

  // Share workflow state (single-view select -> preview -> commit).
  const shareOpen = ref(false)
  const shareRecipientUid = ref('')
  const shareFacetIds = ref<string[]>([])
  const sharePreview = ref<InvestigationSharePreview | null>(null)
  const shareBusy = ref(false)
  const shareStatus = ref<'idle' | 'sent' | 'seat_changed' | 'error'>('idle')
  const lastSentRecipientName = ref('')

  let loadEpoch = 0
  let shareEpoch = 0
  let noteEpoch = 0
  let unmounted = false

  const selectedItem = computed(
    () => items.value.find(item => item.item_id === selectedItemId.value) ?? null,
  )

  function clearShareState(preserveStatus = false) {
    shareEpoch += 1
    shareBusy.value = false
    shareOpen.value = false
    shareRecipientUid.value = ''
    shareFacetIds.value = []
    sharePreview.value = null
    if (!preserveStatus) {
      shareStatus.value = 'idle'
      lastSentRecipientName.value = ''
    }
  }

  function clearAll() {
    loadEpoch += 1
    noteEpoch += 1
    noteBusy.value = false
    items.value = []
    recipients.value = []
    selectedItemId.value = ''
    noteDraft.value = ''
    noteError.value = false
    clearShareState()
  }

  async function refresh(preserveShareNotice = false) {
    const gk = options.gameKey.value
    if (!gk) {
      clearAll()
      return
    }
    // A refreshed projection can contain different grants or a reassigned recipient.
    sharePreview.value = null
    const epoch = ++loadEpoch
    loading.value = true
    try {
      const res = await investigationApi.get(gk, options.viewerQuery?.value)
      if (unmounted || epoch !== loadEpoch) return
      items.value = Array.isArray(res.investigation?.items) ? res.investigation.items : []
      recipients.value = Array.isArray(res.share_recipients) ? res.share_recipients : []
      if (selectedItemId.value && !items.value.some(i => i.item_id === selectedItemId.value)) {
        selectedItemId.value = ''
        clearShareState(preserveShareNotice)
      }
    } catch {
      if (unmounted || epoch !== loadEpoch) return
      items.value = []
      recipients.value = []
    } finally {
      if (!unmounted && epoch === loadEpoch) loading.value = false
    }
  }

  function openItem(itemId: string) {
    if (selectedItemId.value === itemId) {
      selectedItemId.value = ''
      clearShareState()
      return
    }
    noteEpoch += 1
    noteBusy.value = false
    selectedItemId.value = itemId
    noteDraft.value = ''
    noteError.value = false
    clearShareState()
  }

  function startShare(item: InvestigationItemView) {
    selectedItemId.value = item.item_id
    shareOpen.value = true
    shareStatus.value = 'idle'
    lastSentRecipientName.value = ''
    sharePreview.value = null
    // Default: do NOT pre-select all seats or private notes; let player explicitly pick recipient & facets.
    shareRecipientUid.value = ''
    shareFacetIds.value = item.facets.length === 1 ? [item.facets[0]!.facet_id] : []
  }

  function toggleShareFacet(facetId: string) {
    const next = new Set(shareFacetIds.value)
    if (next.has(facetId)) next.delete(facetId)
    else next.add(facetId)
    shareFacetIds.value = [...next]
    sharePreview.value = null
    shareStatus.value = 'idle'
  }

  // Changing recipient MUST immediately invalidate any previous preview to prevent misdirected shares (P0-1).
  watch(shareRecipientUid, () => {
    sharePreview.value = null
    if (shareStatus.value !== 'seat_changed') shareStatus.value = 'idle'
  })

  async function requestSharePreview() {
    const item = selectedItem.value
    if (!item || !shareRecipientUid.value || !shareFacetIds.value.length || shareBusy.value) return
    const epoch = loadEpoch
    const op = ++shareEpoch
    const facets = shareFacetIds.value
    const recipient = shareRecipientUid.value
    shareBusy.value = true
    shareStatus.value = 'idle'
    try {
      const preview = await investigationApi.previewShare(
        options.gameKey.value,
        {
          recipient_uid: shareRecipientUid.value,
          item_id: item.item_id,
          facet_ids: shareFacetIds.value,
        },
        options.viewerQuery?.value,
      )
      if (unmounted || epoch !== loadEpoch || op !== shareEpoch) return
      if (facets !== shareFacetIds.value || recipient !== shareRecipientUid.value) return
      sharePreview.value = preview.ok ? preview : null
      if (!preview.ok) shareStatus.value = 'error'
    } catch {
      if (unmounted || epoch !== loadEpoch || op !== shareEpoch) return
      sharePreview.value = null
      shareStatus.value = 'error'
    } finally {
      if (!unmounted && op === shareEpoch) shareBusy.value = false
    }
  }

  async function confirmShare() {
    const item = selectedItem.value
    const preview = sharePreview.value
    const recipient = recipients.value.find(r => r.uid === shareRecipientUid.value)
    // Never commit without a matching preview for the currently selected recipient.
    if (
      !item
      || !recipient
      || !preview?.ok
      || preview.recipient_uid !== recipient.uid
      || !shareFacetIds.value.length
      || shareBusy.value
    ) {
      sharePreview.value = null
      return
    }
    const epoch = loadEpoch
    const op = ++shareEpoch
    shareBusy.value = true
    try {
      const res = await investigationApi.commitShare(
        options.gameKey.value,
        {
          recipient_uid: recipient.uid,
          expected_recipient_character_id: recipient.character_id,
          item_id: item.item_id,
          facet_ids: shareFacetIds.value,
        },
        options.viewerQuery?.value,
      )
      if (unmounted || epoch !== loadEpoch || op !== shareEpoch) return
      if (res.ok) {
        lastSentRecipientName.value = recipient.character_name
        shareStatus.value = 'sent'
        sharePreview.value = null
      } else if (res.reason === 'recipient_seat_changed') {
        shareStatus.value = 'seat_changed'
        shareRecipientUid.value = ''
        sharePreview.value = null
        await refresh(true)
      } else {
        shareStatus.value = 'error'
      }
    } catch (err) {
      if (unmounted || epoch !== loadEpoch || op !== shareEpoch) return
      if (err instanceof ApiError && err.code === 'recipient_seat_changed') {
        shareStatus.value = 'seat_changed'
        shareRecipientUid.value = ''
        sharePreview.value = null
        await refresh(true)
      } else {
        shareStatus.value = 'error'
      }
    } finally {
      if (!unmounted && op === shareEpoch) shareBusy.value = false
    }
  }

  async function submitPrivateNote() {
    const item = selectedItem.value
    const text = noteDraft.value.trim()
    if (!item || !text || noteBusy.value) return
    const epoch = ++noteEpoch
    noteBusy.value = true
    noteError.value = false
    try {
      const res = await investigationApi.addNote(options.gameKey.value, item.item_id, text, options.viewerQuery?.value)
      if (unmounted || epoch !== noteEpoch) return
      if (res.ok) {
        if (noteDraft.value.trim() === text) noteDraft.value = ''
        await refresh()
      } else {
        noteError.value = true
      }
    } catch {
      if (unmounted || epoch !== noteEpoch) return
      noteError.value = true
    } finally {
      if (!unmounted && epoch === noteEpoch) noteBusy.value = false
    }
  }

  // Clear stale views & pending previews whenever game or viewer seat switches (03-Architecture.md §2.1).
  watch(
    [
      options.gameKey, () => options.activeUserId?.value, () => options.viewerQuery?.value?.user,
      () => options.viewerQuery?.value?.share, () => options.viewerQuery?.value?.delegate,
    ],
    () => {
      clearAll()
      void refresh()
    },
    { immediate: true },
  )

  watch(
    () => options.refreshVersion?.value,
    (next, prev) => {
      if (next !== undefined && next !== prev) void refresh()
    },
  )

  onBeforeUnmount(() => {
    unmounted = true
    loadEpoch += 1
  })

  return {
    items,
    recipients,
    loading,
    selectedItemId,
    selectedItem,
    noteDraft,
    noteBusy,
    noteError,
    shareOpen,
    shareRecipientUid,
    shareFacetIds,
    sharePreview,
    shareBusy,
    shareStatus,
    lastSentRecipientName,
    refresh,
    openItem,
    startShare,
    clearShareState,
    toggleShareFacet,
    requestSharePreview,
    confirmShare,
    submitPrivateNote,
  }
}

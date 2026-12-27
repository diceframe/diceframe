import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import {
  investigationApi,
  type InvestigationItemView,
  type InvestigationSharePreview,
  type InvestigationShareRecipient,
} from '@/api/modules/investigation'

export function useInvestigationEvidence(options: {
  gameKey: Ref<string>
  activeUserId?: Ref<string | undefined>
  refreshVersion?: Ref<number | undefined>
}) {
  const items = ref<InvestigationItemView[]>([])
  const recipients = ref<InvestigationShareRecipient[]>([])
  const loading = ref(false)
  const selectedItemId = ref('')
  const noteDraft = ref('')
  const noteBusy = ref(false)

  // Share workflow state (single-view select -> preview -> commit).
  const shareOpen = ref(false)
  const shareRecipientUid = ref('')
  const shareFacetIds = ref<string[]>([])
  const sharePreview = ref<InvestigationSharePreview | null>(null)
  const shareBusy = ref(false)
  const shareStatus = ref<'idle' | 'sent' | 'seat_changed' | 'error'>('idle')

  let loadEpoch = 0
  let unmounted = false

  const selectedItem = computed(
    () => items.value.find(item => item.item_id === selectedItemId.value) ?? null,
  )

  function clearShareState() {
    shareOpen.value = false
    shareRecipientUid.value = ''
    shareFacetIds.value = []
    sharePreview.value = null
    shareStatus.value = 'idle'
  }

  function clearAll() {
    items.value = []
    recipients.value = []
    selectedItemId.value = ''
    noteDraft.value = ''
    clearShareState()
  }

  async function refresh() {
    const gk = options.gameKey.value
    if (!gk) {
      clearAll()
      return
    }
    const epoch = ++loadEpoch
    loading.value = true
    try {
      const res = await investigationApi.get(gk)
      if (unmounted || epoch !== loadEpoch) return
      items.value = Array.isArray(res.investigation?.items) ? res.investigation.items : []
      recipients.value = Array.isArray(res.share_recipients) ? res.share_recipients : []
      if (selectedItemId.value && !items.value.some(i => i.item_id === selectedItemId.value)) {
        selectedItemId.value = ''
        clearShareState()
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
    selectedItemId.value = itemId
    noteDraft.value = ''
    clearShareState()
  }

  function startShare(item: InvestigationItemView) {
    selectedItemId.value = item.item_id
    shareOpen.value = true
    shareStatus.value = 'idle'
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

  async function requestSharePreview() {
    const item = selectedItem.value
    if (!item || !shareRecipientUid.value || !shareFacetIds.value.length || shareBusy.value) return
    shareBusy.value = true
    shareStatus.value = 'idle'
    try {
      const preview = await investigationApi.previewShare(options.gameKey.value, {
        recipient_uid: shareRecipientUid.value,
        item_id: item.item_id,
        facet_ids: shareFacetIds.value,
      })
      sharePreview.value = preview.ok ? preview : null
      if (!preview.ok) shareStatus.value = 'error'
    } catch {
      sharePreview.value = null
      shareStatus.value = 'error'
    } finally {
      shareBusy.value = false
    }
  }

  async function confirmShare() {
    const item = selectedItem.value
    const recipient = recipients.value.find(r => r.uid === shareRecipientUid.value)
    if (!item || !recipient || !shareFacetIds.value.length || shareBusy.value) return
    shareBusy.value = true
    try {
      const res = await investigationApi.commitShare(options.gameKey.value, {
        recipient_uid: recipient.uid,
        expected_recipient_character_id: recipient.character_id,
        item_id: item.item_id,
        facet_ids: shareFacetIds.value,
      })
      if (res.ok) {
        shareStatus.value = 'sent'
        sharePreview.value = null
      } else if (res.reason === 'recipient_seat_changed') {
        shareStatus.value = 'seat_changed'
        shareRecipientUid.value = ''
        sharePreview.value = null
        await refresh()
      } else {
        shareStatus.value = 'error'
      }
    } catch (err) {
      const msg = String((err as Error | undefined)?.message || '')
      if (msg.includes('recipient_seat_changed') || msg.includes('409')) {
        shareStatus.value = 'seat_changed'
        shareRecipientUid.value = ''
        sharePreview.value = null
        await refresh()
      } else {
        shareStatus.value = 'error'
      }
    } finally {
      shareBusy.value = false
    }
  }

  async function submitPrivateNote() {
    const item = selectedItem.value
    const text = noteDraft.value.trim()
    if (!item || !text || noteBusy.value) return
    noteBusy.value = true
    try {
      const res = await investigationApi.addNote(options.gameKey.value, item.item_id, text)
      if (res.ok) {
        noteDraft.value = ''
        await refresh()
      }
    } finally {
      noteBusy.value = false
    }
  }

  // Clear stale views & pending previews whenever game or viewer seat switches (03-Architecture.md §2.1).
  watch(
    [options.gameKey, () => options.activeUserId?.value],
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
    shareOpen,
    shareRecipientUid,
    shareFacetIds,
    sharePreview,
    shareBusy,
    shareStatus,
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

import { onBeforeUnmount, ref, watch, type Ref } from 'vue'
import type { PlayViewerQuery } from '@/api/modules/games'
import {
  partySplitsApi,
  type PartySubgroupView,
  type RemoteMessageView,
} from '@/api/modules/partySplits'

export function usePartySplits(options: {
  gameKey: Ref<string>
  activeUserId?: Ref<string | undefined>
  viewerQuery?: Ref<PlayViewerQuery | undefined>
  refreshVersion?: Ref<number | undefined>
}) {
  const splitActive = ref(false)
  const groups = ref<Record<string, PartySubgroupView>>({})
  const messages = ref<RemoteMessageView[]>([])
  const draftText = ref('')
  const recipientUid = ref('')
  const busy = ref(false)
  let contextEpoch = 0
  let fetchSeq = 0
  let unmounted = false

  async function refresh() {
    const gk = options.gameKey.value
    if (!gk) {
      splitActive.value = false
      groups.value = {}
      messages.value = []
      return
    }
    const myCtx = contextEpoch
    const myFetch = ++fetchSeq
    try {
      const res = await partySplitsApi.get(gk, options.viewerQuery?.value)
      if (unmounted || myCtx !== contextEpoch || myFetch !== fetchSeq) return
      splitActive.value = Boolean(res.party_splits?.split_active)
      groups.value = res.party_splits?.groups || {}
      messages.value = Array.isArray(res.party_splits?.messages) ? res.party_splits.messages : []
    } catch {
      if (unmounted || myCtx !== contextEpoch || myFetch !== fetchSeq) return
      splitActive.value = false
      groups.value = {}
      messages.value = []
    }
  }

  async function sendRemoteMessage() {
    const gk = options.gameKey.value
    const text = draftText.value.trim()
    const target = recipientUid.value.trim()
    if (!gk || !text || !target || busy.value) return
    const myCtx = contextEpoch
    busy.value = true
    try {
      const res = await partySplitsApi.sendMessage(
        gk,
        { recipient_uid: target, text },
        options.viewerQuery?.value,
      )
      if (!unmounted && myCtx === contextEpoch && res.ok) {
        draftText.value = ''
        await refresh()
      }
    } catch {
      // Preserve draft on failure.
    } finally {
      if (!unmounted && myCtx === contextEpoch) busy.value = false
    }
  }

  watch(
    [options.gameKey, () => options.activeUserId?.value, () => options.viewerQuery?.value?.user],
    () => {
      contextEpoch += 1
      fetchSeq += 1
      splitActive.value = false
      groups.value = {}
      messages.value = []
      draftText.value = ''
      recipientUid.value = ''
      busy.value = false
      void refresh()
    },
    { immediate: true },
  )

  watch(
    () => options.refreshVersion?.value,
    (n, p) => {
      if (n !== undefined && n !== p) void refresh()
    },
  )

  onBeforeUnmount(() => {
    unmounted = true
    contextEpoch += 1
    fetchSeq += 1
  })

  return {
    splitActive,
    groups,
    messages,
    draftText,
    recipientUid,
    busy,
    refresh,
    sendRemoteMessage,
  }
}

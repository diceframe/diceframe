import { onBeforeUnmount, ref, watch, type Ref } from 'vue'
import type { PlayViewerQuery } from '@/api/modules/games'
import { perceptionApi, type PersonalPerceptionOverlay } from '@/api/modules/perception'

export function usePersonalPerception(options: {
  gameKey: Ref<string>
  activeUserId?: Ref<string | undefined>
  viewerQuery?: Ref<PlayViewerQuery | undefined>
  refreshVersion?: Ref<number | undefined>
}) {
  const overlays = ref<PersonalPerceptionOverlay[]>([])
  const readableMode = ref(false)
  const busy = ref(false)
  let epoch = 0
  let unmounted = false

  async function refresh() {
    const gk = options.gameKey.value
    if (!gk) {
      overlays.value = []
      readableMode.value = false
      return
    }
    const myEpoch = ++epoch
    try {
      const res = await perceptionApi.get(gk, options.viewerQuery?.value)
      if (unmounted || myEpoch !== epoch) return
      overlays.value = Array.isArray(res.perception?.overlays) ? res.perception.overlays : []
      readableMode.value = Boolean(res.perception?.readable_mode)
    } catch {
      if (unmounted || myEpoch !== epoch) return
      overlays.value = []
    }
  }

  async function toggleReadableMode(next: boolean) {
    const gk = options.gameKey.value
    if (!gk || busy.value) return
    const myEpoch = epoch
    busy.value = true
    try {
      const res = await perceptionApi.setReadableMode(gk, next, options.viewerQuery?.value)
      if (!unmounted && myEpoch === epoch && res.ok) readableMode.value = Boolean(res.readable_mode)
    } catch {
      // Preserve last authoritative state on network error.
    } finally {
      if (!unmounted && myEpoch === epoch) busy.value = false
    }
  }

  watch(
    [options.gameKey, () => options.activeUserId?.value, () => options.viewerQuery?.value?.user],
    () => {
      epoch += 1
      overlays.value = []
      readableMode.value = false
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
    epoch += 1
  })

  return { overlays, readableMode, busy, refresh, toggleReadableMode }
}

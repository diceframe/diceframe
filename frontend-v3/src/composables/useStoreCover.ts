import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { communityStores } from '@/features/modules/communityStores'

export interface CoverSource {
  id: string
  cover_sha256?: string
  cover_lookup?: boolean
  cover_kind?: string
  source_conflict?: boolean
}

/** Load only visible thumbnails, using the owner's API and its current store binding. */
export function useStoreCover(
  element: Ref<HTMLElement | null>,
  props: Readonly<{ storeId?: string; installedUrl?: string; row: CoverSource }>,
) {
  const remote = ref('')
  const badLocal = ref('')
  const permanentFailed = ref(false)
  const local = computed(() => {
    if (props.storeId !== undefined || props.row.source_conflict || props.installedUrl === badLocal.value) return ''
    return props.installedUrl || ''
  })
  const image = computed(() => local.value || remote.value)
  function rejectImage() {
    if (local.value) badLocal.value = local.value
    else {
      remote.value = ''
      permanentFailed.value = true
    }
  }
  const stop = watch(
    [element, () => props.storeId, () => props.row.id, () => props.row.cover_sha256, () => props.row.cover_lookup, local, () => props.row.source_conflict] as const,
    ([node, store, id, digest, lookup, installed], _, cleanup) => {
      remote.value = ''
      permanentFailed.value = false
      if (!node || installed || props.row.source_conflict) return
      if (digest ? !/^[a-f0-9]{64}$/.test(digest) : (store !== undefined || !lookup)) return
      let disposed = false
      let retryBlocked = false
      let pending: AbortController | undefined
      const hide = () => {
        pending?.abort()
        pending = undefined
        retryBlocked = false
      }
      const load = async () => {
        if (disposed || pending || remote.value || permanentFailed.value || retryBlocked) return
        const request = new AbortController()
        pending = request
        try {
          const result = store === undefined
            ? await communityStores.officialCover(id, digest, request.signal)
            : await communityStores.cover(store, id, digest!, request.signal)
          if (request.signal.aborted) return
          const src = result.cover_data_url
          if (typeof src === 'string' && /^data:image\/jpeg;base64,[a-zA-Z0-9+/]+=*$/.test(src)) remote.value = src
          else permanentFailed.value = true
        } catch {
          if (!request.signal.aborted) retryBlocked = true
        } finally {
          if (pending === request) pending = undefined
        }
      }
      const observer = typeof IntersectionObserver === 'undefined' ? undefined : new IntersectionObserver(entries => {
        if (entries.some(entry => entry.isIntersecting)) void load()
        else hide()
      }, { rootMargin: '200px' })
      cleanup(() => {
        disposed = true
        observer?.disconnect()
        hide()
      })
      if (observer) observer.observe(node)
      else void load()
    },
    { flush: 'post', immediate: true },
  )
  onBeforeUnmount(stop)
  return { image, rejectImage }
}

import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { communityStores } from '@/features/modules/communityStores'

export interface CoverSource {
  id: string
  cover_sha256?: string
  cover_lookup?: boolean
  cover_kind?: string
  source_conflict?: boolean
}

const MAX_CONCURRENT_COVERS = 6
const MAX_CACHE_ENTRIES = 96
const DATA_JPEG_RE = /^data:image\/jpeg;base64,[a-zA-Z0-9+/]+=*$/

let activeRequests = 0
const waitQueue: Array<() => void> = []
const coverCache = new Map<string, string>()
const inFlight = new Map<string, { promise: Promise<string>; controller: AbortController; waiters: number }>()

function acquireSlot(): Promise<void> {
  if (activeRequests < MAX_CONCURRENT_COVERS) {
    activeRequests += 1
    return Promise.resolve()
  }
  return new Promise(resolve => waitQueue.push(resolve))
}

function releaseSlot() {
  const next = waitQueue.shift()
  if (next) next()
  else activeRequests = Math.max(0, activeRequests - 1)
}

function touchCache(key: string, value: string) {
  if (coverCache.has(key)) coverCache.delete(key)
  coverCache.set(key, value)
  while (coverCache.size > MAX_CACHE_ENTRIES) {
    const oldest = coverCache.keys().next().value
    if (oldest === undefined) break
    const evicted = coverCache.get(oldest)
    coverCache.delete(oldest)
    if (evicted?.startsWith('blob:')) URL.revokeObjectURL(evicted)
  }
}

function isSafeLocalUrl(url: string | undefined): url is string {
  if (!url) return false
  return url.startsWith('blob:') || (url.startsWith('/') && !url.startsWith('//'))
}

export function clearStoreCoverCache() {
  for (const value of coverCache.values()) {
    if (value.startsWith('blob:')) URL.revokeObjectURL(value)
  }
  coverCache.clear()
}

function coverKey(store: string | undefined, id: string, digest: string | undefined): string {
  return `${store ?? 'official'}:${id}:${digest || ''}`
}

async function fetchCoverShared(
  key: string,
  store: string | undefined,
  id: string,
  digest: string | undefined,
  signal: AbortSignal,
): Promise<string> {
  const cached = coverCache.get(key)
  if (cached) {
    touchCache(key, cached)
    return cached
  }
  let entry = inFlight.get(key)
  if (!entry) {
    const controller = new AbortController()
    const promise = (async () => {
      await acquireSlot()
      try {
        if (controller.signal.aborted) return ''
        const result = store === undefined
          ? await communityStores.officialCover(id, digest || undefined, controller.signal)
          : await communityStores.cover(store, id, digest!, controller.signal)
        const src = result.cover_data_url
        if (typeof src === 'string' && DATA_JPEG_RE.test(src)) {
          touchCache(key, src)
          return src
        }
        return ''
      } finally {
        releaseSlot()
        if (inFlight.get(key)?.controller === controller) inFlight.delete(key)
      }
    })()
    entry = { promise, controller, waiters: 0 }
    inFlight.set(key, entry)
  }
  const shared = entry
  shared.waiters += 1
  const onAbort = () => {
    shared.waiters -= 1
    if (shared.waiters <= 0) shared.controller.abort()
  }
  signal.addEventListener('abort', onAbort, { once: true })
  try {
    return await shared.promise
  } finally {
    signal.removeEventListener('abort', onAbort)
  }
}

/** Load only visible thumbnails, using the owner's API and its current store binding. */
export function useStoreCover(
  element: Ref<HTMLElement | null>,
  props: Readonly<{ storeId?: string; installedUrl?: string; row: CoverSource }>,
) {
  const remote = ref('')
  const badLocal = ref('')
  const permanentFailed = ref(false)
  let currentKey = ''

  watch(() => props.row.id, () => { badLocal.value = '' })

  const local = computed(() => {
    if (props.storeId !== undefined || props.row.source_conflict || !isSafeLocalUrl(props.installedUrl) || props.installedUrl === badLocal.value) return ''
    return props.installedUrl
  })
  const image = computed(() => local.value || remote.value)
  function rejectImage() {
    if (local.value) badLocal.value = local.value
    else {
      remote.value = ''
      permanentFailed.value = true
      if (currentKey) coverCache.delete(currentKey)
    }
  }
  const stop = watch(
    [element, () => props.storeId, () => props.row.id, () => props.row.cover_sha256, () => props.row.cover_lookup, local, () => props.row.source_conflict] as const,
    ([node, store, id, digest, lookup, installed], _, cleanup) => {
      remote.value = ''
      permanentFailed.value = false
      const normalizedDigest = digest || undefined
      currentKey = coverKey(store, id, normalizedDigest)
      if (!node || installed || props.row.source_conflict) return
      if (normalizedDigest ? !/^[a-f0-9]{64}$/.test(normalizedDigest) : (store !== undefined || !lookup)) return
      let disposed = false
      let retryBlocked = false
      let pending: AbortController | undefined
      const key = currentKey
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
          const src = await fetchCoverShared(key, store, id, normalizedDigest, request.signal)
          if (request.signal.aborted || disposed) return
          if (src) remote.value = src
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

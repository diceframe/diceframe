import { computed, onBeforeUnmount, ref } from 'vue'
import { api, errorMessage } from '@/api/client'
import type { ReaderCatalog } from '@/features/play/adventureReaderModel'

export interface GmScenePayload {
  ok: boolean
  available?: boolean
  reason?: string
  run_id?: string
  permissions?: { gm_only: boolean; run_id: string; owner: string }
  adventure?: Record<string, unknown> | null
  recipe?: string
  scene_view?: Record<string, unknown>
  graph_projection?: Record<string, unknown>
  progress?: Record<string, unknown>
  source_catalog?: ReaderCatalog
  reveals?: Array<Record<string, unknown>>
  deep_link?: { game_key: string; adventure_id: string; ref: string; route: string } | null
  shared_sources?: { status: string; resolution: string }
}

interface SourcePagePayload {
  ok: boolean
  ref?: string
  block?: Record<string, unknown>
  blocks?: Array<Record<string, unknown>>
  next_cursor?: string
  section?: Record<string, unknown>
}

/** GM-only reader state over R5a-1 read-only endpoints; releases requests on unmount. */
export function useAdventureReader(getGameKey: () => string, getRunId: () => string) {
  const scene = ref<GmScenePayload | null>(null)
  const loading = ref(false)
  const error = ref('')
  const activeSectionRef = ref('')
  const activeBlockRef = ref('')
  const blockPayload = ref<Record<string, unknown> | null>(null)
  const sectionBlocks = ref<Array<Record<string, unknown>>>([])
  const sectionCursor = ref('')
  const hasMore = ref(false)
  const relations = ref<Record<string, unknown> | null>(null)
  const searchQuery = ref('')
  const searchCandidates = ref<Array<Record<string, unknown>>>([])
  const deepLinkRef = ref('')

  const controllers = new Set<AbortController>()
  let disposed = false

  const catalog = computed<ReaderCatalog | null>(() => scene.value?.source_catalog || null)
  const currentSceneRef = computed(() => {
    const view = scene.value?.scene_view
    return view && typeof view.current_scene === 'string' ? view.current_scene : ''
  })
  const focusedNodeId = computed(() => String(scene.value?.progress?.focused_node_id || ''))
  const sceneStatus = computed(() => String(scene.value?.scene_view?.scene_status || 'unresolved'))

  function newController(): AbortSignal {
    const current = new AbortController()
    controllers.add(current)
    return current.signal
  }

  function query(path: string, params: Record<string, string>): string {
    const search = new URLSearchParams({ run_id: getRunId(), ...params })
    return `/games/${encodeURIComponent(getGameKey())}${path}?${search.toString()}`
  }

  async function request<T>(path: string, params: Record<string, string>): Promise<T> {
    return api<T>(query(path, params), { signal: newController() })
  }

  async function loadScene(ref = '') {
    loading.value = true
    error.value = ''
    try {
      const res = await request<GmScenePayload>('/gm/scene', ref ? { ref } : {})
      if (disposed) return false
      scene.value = res
      deepLinkRef.value = ref || res.deep_link?.ref || ''
      const first = res.source_catalog?.sections?.[0]?.ref || ''
      if (first && !res.source_catalog?.sections?.some(item => item.ref === activeSectionRef.value)) {
        activeSectionRef.value = first
      }
      if (first && !sectionBlocks.value.length && !activeBlockRef.value) {
        await openSection(first)
      }
      return Boolean(res.available)
    } catch (err) {
      if (!disposed) error.value = errorMessage(err)
      return false
    } finally {
      if (!disposed) loading.value = false
    }
  }

  async function openSection(ref: string) {
    activeSectionRef.value = ref
    activeBlockRef.value = ''
    blockPayload.value = null
    relations.value = null
    deepLinkRef.value = ref
    try {
      const res = await request<SourcePagePayload>('/gm/source', { ref, limit: '3' })
      if (disposed) return false
      sectionBlocks.value = res.blocks || []
      sectionCursor.value = res.next_cursor || ''
      hasMore.value = Boolean(res.next_cursor)
      return true
    } catch (err) {
      if (!disposed) error.value = errorMessage(err)
      return false
    }
  }

  async function loadMoreSection() {
    if (!sectionCursor.value || !activeSectionRef.value) return false
    try {
      const res = await request<SourcePagePayload>('/gm/source', {
        ref: activeSectionRef.value, cursor: sectionCursor.value, limit: '3',
      })
      if (disposed) return false
      sectionBlocks.value = [...sectionBlocks.value, ...(res.blocks || [])]
      sectionCursor.value = res.next_cursor || ''
      hasMore.value = Boolean(res.next_cursor)
      return true
    } catch (err) {
      if (!disposed) error.value = errorMessage(err)
      return false
    }
  }

  async function openBlock(ref: string) {
    activeBlockRef.value = ref
    deepLinkRef.value = ref
    try {
      const [source, rel] = await Promise.all([
        request<SourcePagePayload>('/gm/source', { ref }),
        request<Record<string, unknown>>('/gm/relations', { ref }),
      ])
      if (disposed) return false
      blockPayload.value = source.block || null
      relations.value = rel
      return true
    } catch (err) {
      if (!disposed) error.value = errorMessage(err)
      return false
    }
  }

  async function runSearch(query: string, sectionRef = '') {
    searchQuery.value = query
    if (!query.trim()) {
      searchCandidates.value = []
      return false
    }
    try {
      const params: Record<string, string> = { q: query.trim() }
      if (sectionRef) params.section_ref = sectionRef
      const res = await request<{ ok: boolean; candidates?: Array<Record<string, unknown>> }>('/gm/search', params)
      if (!disposed) searchCandidates.value = res.candidates || []
      return Boolean(res.ok)
    } catch (err) {
      if (!disposed) error.value = errorMessage(err)
      return false
    }
  }

  async function returnToCurrentScene() {
    deepLinkRef.value = ''
    activeBlockRef.value = ''
    blockPayload.value = null
    relations.value = null
    return loadScene('')
  }

  onBeforeUnmount(() => {
    disposed = true
    for (const current of controllers) current.abort()
    controllers.clear()
  })

  return {
    scene, loading, error, activeSectionRef, activeBlockRef, blockPayload,
    sectionBlocks, sectionCursor, hasMore, relations, searchQuery,
    searchCandidates, deepLinkRef, catalog, currentSceneRef, focusedNodeId, sceneStatus,
    loadScene, openSection, loadMoreSection, openBlock, runSearch, returnToCurrentScene,
  }
}

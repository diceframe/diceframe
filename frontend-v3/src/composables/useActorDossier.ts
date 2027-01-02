import { computed, onBeforeUnmount, ref } from 'vue'
import { api, errorMessage } from '@/api/client'

export interface ActorDossierPayload {
  ok: boolean
  ref: string
  name: string
  permissions: { gm_only: boolean; run_id: string; player_has_secret_access: boolean }
  adventure?: Record<string, unknown>
  deep_link?: { game_key: string; adventure_id: string; ref: string; route: string } | null
  roleplay?: {
    actor_view_declared: boolean
    truth: Array<Record<string, unknown>>
    knowledge: Array<Record<string, unknown>>
    dialogue: Array<Record<string, unknown>>
    exposure: Array<Record<string, unknown>>
    description: string
  }
  mechanics?: { available: boolean; statblock: Record<string, unknown> | null; template_ref: string }
  run?: Record<string, unknown>
  source?: {
    source_refs: Array<Record<string, unknown>>
    actor_view: Record<string, unknown> | null
    provenance: Array<Record<string, unknown>>
    see_also_refs: string[]
  }
}

/** Single active dossier identity shared by all four actor entry points. */
const activeRef = ref('')
const open = ref(false)
const dossier = ref<ActorDossierPayload | null>(null)
const loading = ref(false)
const error = ref('')
let controller: AbortController | null = null
let consumers = 0

export function useActorDossier() {
  consumers += 1
  const currentRef = computed(() => activeRef.value)
  const isOpen = computed(() => open.value)

  function close() {
    open.value = false
    controller?.abort()
    controller = null
    loading.value = false
  }

  async function load(gameKey: string, runId: string, ref: string) {
    controller?.abort()
    controller = new AbortController()
    loading.value = true
    error.value = ''
    dossier.value = null
    activeRef.value = ref
    open.value = Boolean(ref)
    if (!ref || !gameKey || !runId) {
      loading.value = false
      return false
    }
    try {
      const query = new URLSearchParams({ run_id: runId, ref })
      const res = await api<ActorDossierPayload>(
        `/games/${encodeURIComponent(gameKey)}/gm/actor?${query.toString()}`,
        { signal: controller.signal },
      )
      if (controller?.signal.aborted) return false
      dossier.value = res
      return Boolean(res.ok)
    } catch (err) {
      if (!controller?.signal.aborted) error.value = errorMessage(err)
      return false
    } finally {
      if (!controller?.signal.aborted) loading.value = false
    }
  }

  function openActor(gameKey: string, runId: string, ref: string) {
    return load(gameKey, runId, ref)
  }

  onBeforeUnmount(() => {
    consumers = Math.max(0, consumers - 1)
    if (consumers === 0) {
      controller?.abort()
      controller = null
    }
  })

  return { activeRef: currentRef, isOpen, dossier, loading, error, openActor, close, load }
}

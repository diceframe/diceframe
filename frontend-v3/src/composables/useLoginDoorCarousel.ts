import { onBeforeUnmount, onMounted, ref, type Ref } from 'vue'

export const LOGIN_DOOR_ROTATE_MS = 7000

export interface LoginDoorCarouselOptions {
  builtinScenes: () => ReadonlyArray<{ id: string }>
  activeSceneId: Ref<string>
  onAdvance?: (sceneId: string) => void
}

export function nextDoorSceneId(
  scenes: ReadonlyArray<{ id: string }>,
  currentId: string,
): string {
  if (scenes.length < 2) return currentId
  const index = scenes.findIndex(scene => scene.id === currentId)
  if (index < 0) return scenes[0]!.id
  return scenes[(index + 1) % scenes.length]!.id
}

export function useLoginDoorCarousel(options: LoginDoorCarouselOptions) {
  const pausedByHover = ref(false)
  const pausedByFocus = ref(false)
  const prefersReducedMotion = ref(false)
  const stopped = ref(false)
  let timer: number | null = null
  let motionQuery: MediaQueryList | null = null

  function onReducedMotionChange(event: MediaQueryListEvent) {
    prefersReducedMotion.value = event.matches
  }

  function advance() {
    if (stopped.value || pausedByHover.value || pausedByFocus.value || prefersReducedMotion.value) return
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
    const scenes = options.builtinScenes()
    const currentId = options.activeSceneId.value
    if (!scenes.some(scene => scene.id === currentId)) return
    const nextId = nextDoorSceneId(scenes, currentId)
    if (nextId === currentId) return
    options.activeSceneId.value = nextId
    options.onAdvance?.(nextId)
  }

  function stop() {
    stopped.value = true
    if (timer !== null) {
      window.clearInterval(timer)
      timer = null
    }
  }

  onMounted(() => {
    if (timer !== null || typeof window === 'undefined') return
    if (typeof window.matchMedia === 'function') {
      motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
      prefersReducedMotion.value = motionQuery.matches
      motionQuery.addEventListener?.('change', onReducedMotionChange)
    }
    timer = window.setInterval(advance, LOGIN_DOOR_ROTATE_MS)
  })

  onBeforeUnmount(() => {
    if (timer !== null) {
      window.clearInterval(timer)
      timer = null
    }
    motionQuery?.removeEventListener?.('change', onReducedMotionChange)
    motionQuery = null
  })

  return { pausedByHover, pausedByFocus, stop }
}

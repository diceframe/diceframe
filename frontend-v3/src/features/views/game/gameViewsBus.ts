import { computed, ref } from 'vue'

const revisions = ref<Record<string, number>>({})

/** Bump the shared per-game revision so every mounted surface host refreshes. */
export function bumpGameViews(gameKey: string) {
  const key = String(gameKey || '')
  if (!key) return
  revisions.value = { ...revisions.value, [key]: (revisions.value[key] || 0) + 1 }
}

export function useGameViewsRevision(gameKeySource: () => string) {
  return computed(() => revisions.value[String(gameKeySource() || '')] || 0)
}

import { computed, onBeforeUnmount, ref, watch, type ComputedRef, type Ref } from 'vue'
import type { RouteLocationNormalizedLoaded, Router } from 'vue-router'
import { api, hasAccessToken, isNotFoundError, retryOnRateLimit } from '@/api/client'
import type {
  CharacterListResponse,
  GameDetail,
  HealthResponse,
  PlayerContextResponse,
  RuleMeta,
} from '@/api/types'
import { activePeerGameClient } from '@/peer/game/bridge'
import { queryString } from '@/stores/gameContext'
import { isAbortError } from '@/utils/abort'
import { isStoredPlayerMember } from '@/utils/joinIdentity'
import { readSeatToken, storeSeatToken } from '@/utils/seatToken'

export interface PlaySessionSnapshot {
  readonly generation: number
  readonly gameKey: string
  readonly viewerId: string
  readonly signal: AbortSignal
  isCurrent: () => boolean
}

export interface PlaySessionGameBinding {
  currentGame: Ref<string>
  userId: Ref<string>
  isGm: ComputedRef<boolean> | Ref<boolean>
  error: Ref<string>
  refresh: (silent?: boolean) => Promise<boolean | undefined>
  connect: () => Promise<void> | void
}

export interface PlaySessionLifecycleOptions {
  game: PlaySessionGameBinding
  route: RouteLocationNormalizedLoaded
  router: Router
  formatError: (error: unknown) => string
  reportError: (message: string) => void
}

/**
 * Owns PlayView session identity, generation-based stale-response guarding,
 * abort lifecycle, and in-flight duplicate-submission suppression across
 * HTTP, SSE, and P2P game switches.
 */
export function usePlaySessionLifecycle(options: PlaySessionLifecycleOptions) {
  const { game, route, router, formatError, reportError } = options

  const ruleMeta = ref<RuleMeta>({})
  const health = ref<HealthResponse>({ events: [] })
  const preview = ref(false)
  const delegate = ref(false)

  let generation = 0
  let contextLoadSeq = 0
  let disposed = false
  let controller = new AbortController()
  const inFlightKeys = ref<Set<string>>(new Set())
  const sessionChangeListeners = new Set<() => void>()

  const unresolvedHealthCount = computed(() => (
    (health.value.events || []).filter(event => !event.resolved && !event.ignored).length
  ))

  function resetSessionBoundary(clearContextState: boolean) {
    generation += 1
    contextLoadSeq += 1
    controller.abort()
    controller = new AbortController()
    if (inFlightKeys.value.size > 0) {
      inFlightKeys.value = new Set()
    }
    if (clearContextState) {
      ruleMeta.value = {}
      health.value = { events: [] }
      preview.value = false
      delegate.value = route.query.delegate === '1'
    }
    for (const listener of sessionChangeListeners) {
      listener()
    }
  }

  function capture(): PlaySessionSnapshot {
    const capturedGeneration = generation
    const capturedGameKey = game.currentGame.value
    const capturedViewerId = game.userId.value
    const signal = controller.signal
    return {
      generation: capturedGeneration,
      gameKey: capturedGameKey,
      viewerId: capturedViewerId,
      signal,
      isCurrent: () => (
        !disposed
        && generation === capturedGeneration
        && game.currentGame.value === capturedGameKey
        && game.userId.value === capturedViewerId
      ),
    }
  }

  function isActionBusy(actionKey: string): boolean {
    return inFlightKeys.value.has(actionKey)
  }

  function markBusy(actionKey: string) {
    const next = new Set(inFlightKeys.value)
    next.add(actionKey)
    inFlightKeys.value = next
  }

  function clearBusy(actionKey: string) {
    if (!inFlightKeys.value.has(actionKey)) return
    const next = new Set(inFlightKeys.value)
    next.delete(actionKey)
    inFlightKeys.value = next
  }

  /**
   * Executes an async action under both session-identity and duplicate-submit guards.
   * - Concurrent calls with the same `actionKey` in the same session are ignored.
   * - If the game/viewer changes before completion, the late result is marked `stale`
   *   and does not clear or mutate the new session's in-flight set.
   */
  async function runExclusive<T>(
    actionKey: string,
    task: (session: PlaySessionSnapshot) => Promise<T>,
  ): Promise<{ executed: boolean; stale: boolean; value?: T }> {
    const session = capture()
    if (!session.gameKey || inFlightKeys.value.has(actionKey)) {
      return { executed: false, stale: false }
    }
    markBusy(actionKey)
    try {
      const value = await task(session)
      if (!session.isCurrent()) {
        return { executed: true, stale: true }
      }
      return { executed: true, stale: false, value }
    } finally {
      if (session.isCurrent()) {
        clearBusy(actionKey)
      }
    }
  }

  function onSessionChange(listener: () => void): () => void {
    sessionChangeListeners.add(listener)
    return () => { sessionChangeListeners.delete(listener) }
  }

  /**
   * Suspends the session while a kept-alive PlayView is hidden: abort in-flight
   * requests without invalidating the current session identity, so reactivation
   * can refresh in place. Every catch downstream must ignore AbortError.
   */
  function pause() {
    controller.abort()
    controller = new AbortController()
  }

  function syncPlayRoute() {
    if (route.name === 'play' && game.currentGame.value && !route.query.game) {
      router.replace({ name: 'play', query: { ...route.query, game: game.currentGame.value } })
    }
  }

  function toggleDelegate() {
    delegate.value = !delegate.value
    router.replace({ query: { ...route.query, delegate: delegate.value ? '1' : undefined } })
  }

  /**
   * A share-link player acts through its seat token. A player who joined before
   * seat tokens existed still has a session bound to the seat: claim that seat's
   * first token once. If the seat already has a credential elsewhere (or this
   * session is not bound), only a GM link can bring this device back in.
   */
  async function ensureSeatToken(session: PlaySessionSnapshot): Promise<boolean> {
    const gk = session.gameKey
    if (!gk || hasAccessToken() || activePeerGameClient()) return true
    if (!route.query.user && !route.query.share) return true
    if (readSeatToken(gk)) return true
    try {
      const r = await retryOnRateLimit(() => api<{ seat_token: string }>(
        `/games/${encodeURIComponent(gk)}/seat-token/claim`,
        { method: 'POST', body: '{}', signal: session.signal },
      ))
      if (!session.isCurrent()) return false
      storeSeatToken(gk, r.seat_token)
      return true
    } catch (e: unknown) {
      if (isAbortError(e) || !session.isCurrent()) return false
      localStorage.removeItem('trpg_play_user_' + gk)
      router.replace({ name: 'join', query: { game: gk, share: '1', notice: 'seat' } })
      return false
    }
  }

  async function loadPlayContext(): Promise<void> {
    const initialGameKey = game.currentGame.value
    if (!initialGameKey) return
    let session = capture()
    const loadSeq = ++contextLoadSeq
    const isActiveLoad = () => loadSeq === contextLoadSeq && session.isCurrent()

    syncPlayRoute()
    // Shared player links without a user query belong on the character creation flow.
    if (route.query.share && !route.query.user && !hasAccessToken()) {
      router.replace({ name: 'join', query: { game: initialGameKey, share: '1' } })
      return
    }

    // A player may return to a previously bookmarked /play URL after joining
    // through the connection flow. Restore the local player identity before
    // loading actions; otherwise requests have no user query and the backend
    // correctly rejects them as "not joined".
    let memberValidated = false
    if (!route.query.user && !hasAccessToken()) {
      const storedUid = localStorage.getItem('trpg_play_user_' + initialGameKey) || ''
      if (storedUid) {
        try {
          const d = await api<GameDetail>(
            `/games/${encodeURIComponent(initialGameKey)}`,
            { signal: session.signal },
          )
          if (!isActiveLoad()) return
          if (isStoredPlayerMember(d, storedUid)) {
            memberValidated = true
            // Fall through to the normal load below instead of returning, so
            // ruleMeta / player-context / health load with the restored identity.
            await router.replace({
              name: 'play',
              query: { ...route.query, game: initialGameKey, user: storedUid, share: '1' },
            })
            if (disposed || game.currentGame.value !== initialGameKey) return
            session = capture()
            contextLoadSeq += 1
            // Re-pin loadSeq after intentional same-game identity restoration.
          }
        } catch (e: unknown) {
          if (isAbortError(e) || !isActiveLoad()) return
          // Keep the existing page if the identity check is temporarily unavailable.
        }
      }
    }
    const pinnedLoadSeq = contextLoadSeq
    const stillActive = () => pinnedLoadSeq === contextLoadSeq && session.isCurrent()

    // 被踢/身份过期的玩家直连 play 链接时，SSE 与私聊接口会持续 403「未加入本局」。
    // 先独立校验一次成员资格（不依赖 refresh，因其 private-log 403 会中断整组请求），
    // 失效则清掉本地身份缓存，送回加入页走重新加入（GM 有 access_token，不受影响）。
    const linkUid = queryString(route.query.user)
    if (linkUid && !hasAccessToken() && !memberValidated) {
      try {
        const d = await api<GameDetail>(
          `/games/${encodeURIComponent(session.gameKey)}`,
          { signal: session.signal },
        )
        if (!stillActive()) return
        if (!isStoredPlayerMember(d, linkUid)) {
          localStorage.removeItem('trpg_play_user_' + session.gameKey)
          router.replace({ name: 'join', query: { game: session.gameKey, share: '1' } })
          return
        }
      } catch (e: unknown) {
        if (isAbortError(e) || !stillActive()) return
        // 校验请求本身失败（网络抖动/后端重启）：保持旧行为留在本页，下次刷新重试。
      }
    }

    if (!(await ensureSeatToken(session))) return
    if (!stillActive()) return

    if (!route.query.user) {
      try {
        await retryOnRateLimit(() => api(
          `/games/${encodeURIComponent(session.gameKey)}/claim-gm`,
          { method: 'POST', body: '{}', signal: session.signal },
        ))
      } catch (e: unknown) {
        if (isAbortError(e) || !stillActive()) return
        if (!isNotFoundError(e)) game.error.value = formatError(e)
      }
    }
    if (!stillActive()) return

    await game.refresh()
    if (!stillActive() || !game.currentGame.value) return
    game.connect()

    try {
      const healthRequest: Promise<HealthResponse> = game.isGm.value
        ? api<HealthResponse>(
          `/games/${encodeURIComponent(session.gameKey)}/health?include_resolved=true`,
          { signal: session.signal },
        )
        : Promise.resolve({ events: [] })
      const [chars, context, h] = await Promise.all([
        api<CharacterListResponse>(
          `/games/${encodeURIComponent(session.gameKey)}/characters`,
          { signal: session.signal },
        ),
        api<PlayerContextResponse>(
          `/games/${encodeURIComponent(session.gameKey)}/player-context`,
          { signal: session.signal },
        ).catch(() => ({ preview: false })),
        healthRequest,
      ])
      if (!stillActive()) return
      ruleMeta.value = {
        ...(chars.rule_meta || {}),
        attributes: (chars.rule_attrs || []).map(a => ({
          key: a.key, name: a.name, name_en: a.name_en, min: a.min, max: a.max,
        })),
        rule_special_stats: chars.rule_special_stats || [],
      }
      health.value = h
      preview.value = !!context.preview
      delegate.value = route.query.delegate === '1'
    } catch (e: unknown) {
      if (isAbortError(e) || !stillActive()) return
      reportError(formatError(e))
    }
  }

  async function resolveHealth(id: string, action: string): Promise<void> {
    await runExclusive(`health:${id}:${action}`, async (session) => {
      try {
        await api(
          `/games/${encodeURIComponent(session.gameKey)}/health/${encodeURIComponent(id)}/${action}`,
          { method: 'POST', body: '{}', signal: session.signal },
        )
        if (!session.isCurrent()) return
        // Same projection as loadPlayContext: resolved entries stay visible to
        // the GM after a decision instead of disappearing from the panel.
        const nextHealth = await api<HealthResponse>(
          `/games/${encodeURIComponent(session.gameKey)}/health?include_resolved=true`,
          { signal: session.signal },
        )
        if (!session.isCurrent()) return
        health.value = nextHealth
      } catch (error: unknown) {
        if (isAbortError(error) || !session.isCurrent()) return
        reportError(formatError(error))
      }
    })
  }

  // Synchronously invalidate prior session on game or viewer switch (handles A -> B -> A).
  watch(
    [() => game.currentGame.value, () => game.userId.value],
    ([nextGame, nextViewer], [prevGame, prevViewer]) => {
      if (nextGame === prevGame && nextViewer === prevViewer) return
      resetSessionBoundary(nextGame !== prevGame)
    },
    { flush: 'sync' },
  )

  onBeforeUnmount(() => {
    disposed = true
    generation += 1
    contextLoadSeq += 1
    controller.abort()
    inFlightKeys.value = new Set()
    sessionChangeListeners.clear()
  })

  return {
    ruleMeta,
    health,
    unresolvedHealthCount,
    preview,
    delegate,
    inFlightKeys,
    capture,
    isActionBusy,
    runExclusive,
    pause,
    onSessionChange,
    syncPlayRoute,
    toggleDelegate,
    loadPlayContext,
    resolveHealth,
  }
}

export type PlaySessionLifecycle = ReturnType<typeof usePlaySessionLifecycle>

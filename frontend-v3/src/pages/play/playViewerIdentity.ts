import type { GameDetail } from '@/api/types'

export interface PlayIdentityInput {
  game: GameDetail | null
  isPreview: boolean
  routeUser: string
  routeShare: string
  hasAccessToken: boolean
  contextUserId: string
  viewingUserId: string
}

export interface PlayIdentityState {
  isGm: boolean
  authenticatedActorId: string
  effectiveActorId: string
}

/**
 * Resolves authoritative GM status and acting seat identity from server-projected
 * `game.viewer` + `/player-context`, decoupled from sidebar inspection (`viewingUserId`).
 *
 * - Viewing a teammate never strips local passwordless owner/GM authority.
 * - Solo/GM mode preserves seat-switching proxy actions via `viewingUserId`.
 * - Non-GM players viewing a teammate keep their own `authenticatedActorId` for
 *   actions, Push/Luck decisions, economy approvals, and edit permissions.
 */
export function resolvePlayIdentity(input: PlayIdentityInput): PlayIdentityState {
  const { game, isPreview, routeUser, routeShare, hasAccessToken, contextUserId, viewingUserId } = input
  const isPlayerRoute = Boolean(routeUser || routeShare)
  const viewerKind = String(game?.viewer?.kind || '').trim().toLowerCase()
  const viewerUid = String(game?.viewer?.uid || '').trim()
  const gmUid = String(game?.gm_uid || '').trim()

  const authenticatedActorId = viewerUid
    || String(contextUserId || '').trim()
    || String(routeUser || '').trim()
    || (!isPlayerRoute && gmUid ? gmUid : '')

  let isGm = false
  if (game && !isPreview) {
    if (viewerKind === 'gm' || viewerKind === 'owner') {
      isGm = true
    } else if (viewerKind === 'seat' || viewerKind === 'outsider') {
      isGm = false
    } else if (routeUser) {
      isGm = Boolean(gmUid && gmUid === routeUser)
    } else if (routeShare) {
      isGm = false
    } else if (hasAccessToken) {
      isGm = true
    } else {
      isGm = !isPlayerRoute && (!gmUid || authenticatedActorId === gmUid)
    }
  }

  const effectiveActorId = isGm
    ? (viewingUserId || authenticatedActorId)
    : (authenticatedActorId || viewingUserId)

  return {
    isGm,
    authenticatedActorId,
    effectiveActorId,
  }
}

import { api, invalidateApiCache, storeSeatToken } from '@/api/client'
import {
  activeGuestRelaySession,
  saveRecentFriendRoom,
  setActiveGuestRelaySession,
  type ActiveGuestRelaySession,
} from '@/features/peer/guestSession'

export interface GuestRelayCreateResponse {
  ok: boolean
  session_id: string
  stream_token: string
  remote_origin: string
  game_key: string
  seat_token?: string
  route_path?: '/join' | '/play'
  world_name?: string
  has_room_password?: boolean
  player_access_open?: boolean
}

export async function openGuestRelayFromInvite(
  inviteUrl: string,
  options: { trustSelfSigned?: boolean } = {},
): Promise<{ session: ActiveGuestRelaySession; seatToken: string }> {
  // Always clean up any previous guest relay session before opening a new one.
  await leaveGuestRelaySession()
  const res = await api<GuestRelayCreateResponse>('/guest-relay/sessions', {
    method: 'POST',
    body: JSON.stringify({
      invite_url: inviteUrl,
      trust_self_signed: Boolean(options.trustSelfSigned),
    }),
  })
  const session: ActiveGuestRelaySession = {
    sessionId: res.session_id,
    streamToken: res.stream_token,
    remoteOrigin: res.remote_origin,
    gameKey: res.game_key,
    worldName: res.world_name || res.game_key,
    inviteUrl,
    hasRoomPassword: Boolean(res.has_room_password),
    routePath: res.route_path === '/play' ? '/play' : '/join',
    connectedAt: Date.now(),
  }
  setActiveGuestRelaySession(session)
  invalidateApiCache()
  const seatToken = String(res.seat_token || '').trim()
  if (seatToken) {
    storeSeatToken(session.gameKey, seatToken)
  }
  saveRecentFriendRoom({
    kind: 'link',
    gameKey: session.gameKey,
    worldName: session.worldName,
    remoteOrigin: session.remoteOrigin,
    inviteUrl,
  })
  return { session, seatToken }
}

export async function leaveGuestRelaySession(): Promise<void> {
  const current = activeGuestRelaySession()
  setActiveGuestRelaySession(null)
  invalidateApiCache()
  if (!current) return
  try {
    await api(`/guest-relay/sessions/${encodeURIComponent(current.sessionId)}`, {
      method: 'DELETE',
    })
  } catch {
    // Best-effort cleanup; backend TTL purges idle sessions automatically.
  }
}

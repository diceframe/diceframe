import { ref } from 'vue'

export interface ActiveGuestRelaySession {
  sessionId: string
  streamToken: string
  remoteOrigin: string
  gameKey: string
  worldName: string
  inviteUrl: string
  hasRoomPassword: boolean
  routePath: '/join' | '/play'
  connectedAt: number
}

export interface RecentFriendRoom {
  id: string
  kind: 'link' | 'hubless' | 'manual'
  gameKey: string
  worldName: string
  remoteOrigin: string
  inviteUrl?: string
  actorName?: string
  lastPlayedAt: number
}

const RECENT_ROOMS_KEY = 'diceframe_recent_friend_rooms_v1'
const MAX_RECENT_ROOMS = 20

const activeSession = ref<ActiveGuestRelaySession | null>(null)

export function activeGuestRelaySession(): ActiveGuestRelaySession | null {
  return activeSession.value
}

export function useGuestRelaySessionRef() {
  return activeSession
}

export function setActiveGuestRelaySession(session: ActiveGuestRelaySession | null): void {
  activeSession.value = session
}

export function isGuestRelayActiveForGame(gameKey: string): boolean {
  const current = activeSession.value
  return Boolean(current && current.gameKey === gameKey)
}

export function guestRelayHandlesPath(path: string): boolean {
  const current = activeSession.value
  if (!current) return false
  const clean = path.split('?', 1)[0] || ''
  const normalized = clean.startsWith('/api') ? clean : `/api${clean.startsWith('/') ? clean : `/${clean}`}`
  const encodedKey = encodeURIComponent(current.gameKey)
  const rawPrefix = `/api/games/${current.gameKey}`
  const encPrefix = `/api/games/${encodedKey}`
  if (
    normalized === rawPrefix
    || normalized === encPrefix
    || normalized.startsWith(`${rawPrefix}/`)
    || normalized.startsWith(`${encPrefix}/`)
  ) {
    return true
  }
  return normalized === '/api/rules' || normalized.startsWith('/api/rules/')
}

export function buildGuestRelayProxyUrl(path: string): string | null {
  const current = activeSession.value
  if (!current || !guestRelayHandlesPath(path)) return null
  const [rawPathname, rawQuery = ''] = path.split('?', 2)
  const apiPath = rawPathname.startsWith('/api')
    ? rawPathname
    : `/api${rawPathname.startsWith('/') ? rawPathname : `/${rawPathname}`}`
  const base = `/api/guest-relay/sessions/${encodeURIComponent(current.sessionId)}/proxy${apiPath}`
  return rawQuery ? `${base}?${rawQuery}` : base
}

export function buildGuestRelayEventsUrl(ticket: string, cursor = ''): string | null {
  const current = activeSession.value
  if (!current) return null
  const params = new URLSearchParams({
    relay_token: current.streamToken,
    ticket,
  })
  if (cursor) params.set('cursor', cursor)
  return `/api/guest-relay/sessions/${encodeURIComponent(current.sessionId)}/events?${params.toString()}`
}

export function guestRelayStorageScope(): string {
  const current = activeSession.value
  return current ? `relay:${current.remoteOrigin}` : ''
}

export function listRecentFriendRooms(): RecentFriendRoom[] {
  try {
    const raw = localStorage.getItem(RECENT_ROOMS_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter((item): item is RecentFriendRoom => (
        Boolean(item && typeof item === 'object' && typeof item.id === 'string' && typeof item.gameKey === 'string')
      ))
      .sort((a, b) => Number(b.lastPlayedAt || 0) - Number(a.lastPlayedAt || 0))
      .slice(0, MAX_RECENT_ROOMS)
  } catch {
    return []
  }
}

export function saveRecentFriendRoom(entry: Omit<RecentFriendRoom, 'id' | 'lastPlayedAt'> & { id?: string }): RecentFriendRoom[] {
  const id = entry.id || `${entry.kind}:${entry.remoteOrigin}:${entry.gameKey}`
  const nextItem: RecentFriendRoom = {
    id,
    kind: entry.kind,
    gameKey: entry.gameKey,
    worldName: entry.worldName || entry.gameKey,
    remoteOrigin: entry.remoteOrigin,
    inviteUrl: entry.inviteUrl,
    actorName: entry.actorName,
    lastPlayedAt: Date.now(),
  }
  const existing = listRecentFriendRooms().filter(item => item.id !== id)
  const merged = [nextItem, ...existing].slice(0, MAX_RECENT_ROOMS)
  try {
    localStorage.setItem(RECENT_ROOMS_KEY, JSON.stringify(merged))
  } catch { /* ignore */ }
  return merged
}

export function removeRecentFriendRoom(id: string): RecentFriendRoom[] {
  const remaining = listRecentFriendRooms().filter(item => item.id !== id)
  try {
    localStorage.setItem(RECENT_ROOMS_KEY, JSON.stringify(remaining))
  } catch { /* ignore */ }
  return remaining
}

export function updateRecentFriendRoomActor(gameKey: string, remoteOrigin: string, actorName: string): void {
  if (!actorName.trim()) return
  const rooms = listRecentFriendRooms()
  const idx = rooms.findIndex(r => r.gameKey === gameKey && r.remoteOrigin === remoteOrigin)
  if (idx < 0) return
  rooms[idx] = { ...rooms[idx]!, actorName: actorName.trim(), lastPlayedAt: Date.now() }
  try {
    localStorage.setItem(RECENT_ROOMS_KEY, JSON.stringify(rooms))
  } catch { /* ignore */ }
}

import type { PeerLocalApiExecutor } from '@/peer/game/bridge'
import type { PeerSignalingMode } from '@/peer/session/MultiPeerConnectionSession'

export interface MultiStartOptions {
  mode?: PeerSignalingMode
  isHost: boolean
  localPeerId: string
  token: string
  hostPeerId: string
  guestPeerIds: readonly string[]
  roomCode: string
  websocketUrl: string
  stunUrls: readonly string[]
  iceServers?: readonly RTCIceServer[]
  gameKey: string
  gameTitle?: string
  localApi?: PeerLocalApiExecutor
  guestActorIds?: Record<string, string>
  boundActorIds?: Record<string, string>
  assignedActorId?: string
  seatProofs?: Record<string, string>
  roomSecret?: string
  relayUrls?: string[]
  experimentalScale?: boolean
}

export interface PersistedPeerSession {
  mode?: PeerSignalingMode
  isHost: boolean
  localPeerId: string
  token: string
  hostPeerId: string
  guestPeerIds: string[]
  roomCode: string
  websocketUrl: string
  stunUrls: string[]
  gameKey: string
  gameTitle?: string
  guestActorIds?: Record<string, string>
  boundActorIds?: Record<string, string>
  assignedActorId?: string
  seatProofs?: Record<string, string>
  roomSecret?: string
  relayUrls?: string[]
  experimentalScale?: boolean
  savedAt: number
}

const PERSIST_KEY = 'diceframe_peer_session'
const PERSIST_TTL_MS = 4 * 60 * 60 * 1000

export function readPersistedPeerSession(): PersistedPeerSession | null {
  try {
    const raw = localStorage.getItem(PERSIST_KEY)
    if (!raw) return null
    const value = JSON.parse(raw) as PersistedPeerSession
    if (!value || typeof value !== 'object' || !value.gameKey || !value.localPeerId) return null
    if (!Array.isArray(value.guestPeerIds) || !value.guestPeerIds.length) return null
    if (Date.now() - Number(value.savedAt || 0) > PERSIST_TTL_MS) return null
    return value
  } catch {
    return null
  }
}

export function writePersistedPeerSession(options: MultiStartOptions): void {
  if (options.mode === 'manual') return
  const value: PersistedPeerSession = {
    mode: options.mode ?? 'hub',
    isHost: options.isHost,
    localPeerId: options.localPeerId,
    token: options.token,
    hostPeerId: options.hostPeerId,
    guestPeerIds: [...options.guestPeerIds],
    roomCode: options.roomCode,
    websocketUrl: options.websocketUrl,
    stunUrls: [...options.stunUrls],
    gameKey: options.gameKey,
    gameTitle: options.gameTitle,
    guestActorIds: { ...(options.guestActorIds || {}) },
    boundActorIds: { ...(options.boundActorIds || {}) },
    assignedActorId: options.assignedActorId || '',
    seatProofs: options.seatProofs ? { ...options.seatProofs } : undefined,
    roomSecret: options.roomSecret,
    relayUrls: options.relayUrls ? [...options.relayUrls] : undefined,
    experimentalScale: options.experimentalScale,
    savedAt: Date.now(),
  }
  try {
    localStorage.setItem(PERSIST_KEY, JSON.stringify(value))
  } catch { /* ignore */ }
}

export function clearPersistedPeerSession(): void {
  try {
    localStorage.removeItem(PERSIST_KEY)
  } catch { /* ignore */ }
}

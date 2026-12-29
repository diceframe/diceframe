import type { PeerLocalApiExecutor } from '@/peer/game/bridge'
import type { EncodedHublessInvite } from '@/peer/hubless/inviteFormats'
import type { HublessRoomFactory } from '@/peer/hubless/trysteroAdapter'
import type { PeerSignalingMode } from '@/peer/session/MultiPeerConnectionSession'

export type RelaySelectionMode = 'auto' | 'custom' | 'default'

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
  relaySelectionMode?: RelaySelectionMode
  experimentalScale?: boolean
  hublessInvites?: EncodedHublessInvite[]
  hublessRoomFactory?: HublessRoomFactory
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
  relaySelectionMode?: RelaySelectionMode
  experimentalScale?: boolean
  hublessInvites?: EncodedHublessInvite[]
  savedAt: number
}

const PERSIST_KEY = 'diceframe_peer_session'
const LAST_MODE_KEY = 'diceframe_peer_last_mode'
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
  const effectiveMode = options.mode ?? 'hub'
  writeLastPeerMode(effectiveMode)
  if (effectiveMode === 'manual') {
    clearPersistedPeerSession(false)
    return
  }
  const value: PersistedPeerSession = {
    mode: effectiveMode,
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
    relaySelectionMode: options.relaySelectionMode,
    experimentalScale: options.experimentalScale,
    hublessInvites: options.hublessInvites ? [...options.hublessInvites] : undefined,
    savedAt: Date.now(),
  }
  try {
    localStorage.setItem(PERSIST_KEY, JSON.stringify(value))
  } catch { /* ignore */ }
}

export function clearPersistedPeerSession(clearModeHint = true): void {
  try {
    localStorage.removeItem(PERSIST_KEY)
    if (clearModeHint) sessionStorage.removeItem(LAST_MODE_KEY)
  } catch { /* ignore */ }
}

export function writeLastPeerMode(mode: PeerSignalingMode): void {
  try {
    sessionStorage.setItem(LAST_MODE_KEY, mode)
  } catch { /* ignore */ }
}

export function readLastPeerMode(): PeerSignalingMode | '' {
  try {
    const value = sessionStorage.getItem(LAST_MODE_KEY)
    return value === 'hub' || value === 'hubless' || value === 'manual' ? value : ''
  } catch {
    return ''
  }
}

export function scrubPeerFromPersistedOptions(
  options: MultiStartOptions,
  peerId: string,
): MultiStartOptions {
  const nextGuestIds = options.guestPeerIds.filter(id => id !== peerId)
  const nextProofs = options.seatProofs ? { ...options.seatProofs } : undefined
  if (nextProofs) delete nextProofs[peerId]
  const nextGuestActors = { ...(options.guestActorIds || {}) }
  delete nextGuestActors[peerId]
  const nextBoundActors = { ...(options.boundActorIds || {}) }
  delete nextBoundActors[peerId]
  const nextInvites = options.hublessInvites
    ? options.hublessInvites.filter(inv => inv.peerId !== peerId)
    : undefined
  return {
    ...options,
    guestPeerIds: nextGuestIds,
    seatProofs: nextProofs,
    guestActorIds: nextGuestActors,
    boundActorIds: nextBoundActors,
    hublessInvites: nextInvites,
  }
}

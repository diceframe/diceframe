import { apiBlob } from '@/api/client'
import type { PeerLocalApiExecutor } from '@/peer/game/bridge'
import type { HublessPeerInvite, ManualOfferBundle } from '@/peer/hubless/inviteFormats'
import type { HublessRoomFactory, RelaySocketsProvider, RelaySocketStatus } from '@/peer/hubless/trysteroAdapter'
import type { PeerInviteTarget } from '@/peer/inviteCode'
import type { PeerSignalingMode } from '@/peer/session/MultiPeerConnectionSession'
import type { MultiStartOptions } from '@/peer/store/peerSessionStorage'

const RELAY_POLL_INTERVAL_MS = 2_000

export interface ActiveManualSeat {
  peerId: string
  actorId?: string
  actorName?: string
  offerCode: string
  expiresAt: string
}

export interface StartMultiBehavior {
  preservePersistedOnError?: boolean
  relaySocketsProvider?: RelaySocketsProvider
}

export interface ManualHostOfferParams {
  gameKey: string
  gameTitle?: string
  target?: PeerInviteTarget
  stunUrls: readonly string[]
  iceServers?: readonly RTCIceServer[]
  localApi: PeerLocalApiExecutor
}

export async function defaultBinaryExecutor(path: string): Promise<{ blob: Blob; contentType: string }> {
  const res = await apiBlob(path)
  const blob = await res.blob()
  return { blob, contentType: res.headers.get('Content-Type') || blob.type || '' }
}

export function requiredLocalApi(value: PeerLocalApiExecutor | undefined): PeerLocalApiExecutor {
  if (!value) throw new Error('host_game_api_required')
  return value
}

export function cloneMultiStartOptions(
  options: MultiStartOptions,
  effectiveMode: PeerSignalingMode,
): MultiStartOptions {
  return {
    ...options,
    mode: effectiveMode,
    guestPeerIds: [...options.guestPeerIds],
    guestActorIds: { ...(options.guestActorIds || {}) },
    boundActorIds: { ...(options.boundActorIds || {}) },
    seatProofs: options.seatProofs ? { ...options.seatProofs } : undefined,
    hublessInvites: options.hublessInvites ? [...options.hublessInvites] : undefined,
  }
}

export function buildHublessGuestStartOptions(
  invite: HublessPeerInvite,
  stunOverride?: readonly string[],
  roomFactory?: HublessRoomFactory,
): MultiStartOptions {
  return {
    mode: 'hubless',
    isHost: false,
    localPeerId: invite.peerId,
    token: invite.roomSecret,
    hostPeerId: invite.hostPeerId,
    guestPeerIds: [invite.peerId],
    roomCode: invite.roomId,
    websocketUrl: '',
    stunUrls: stunOverride ?? invite.stunUrls,
    gameKey: invite.gameKey,
    gameTitle: invite.gameTitle,
    assignedActorId: invite.actorId,
    seatProofs: { [invite.peerId]: invite.seatProof },
    roomSecret: invite.roomSecret,
    relayUrls: invite.relays,
    experimentalScale: invite.experimentalScale,
    hublessRoomFactory: roomFactory,
  }
}

export function buildManualHostStartOptions(
  params: ManualHostOfferParams,
  hostPeerId: string,
  guestPeerId: string,
  roomCode: string,
  seatProof: string,
): MultiStartOptions {
  return {
    mode: 'manual',
    isHost: true,
    localPeerId: hostPeerId,
    token: seatProof,
    hostPeerId,
    guestPeerIds: [guestPeerId],
    roomCode,
    websocketUrl: '',
    stunUrls: params.stunUrls,
    iceServers: params.iceServers,
    gameKey: params.gameKey,
    gameTitle: params.gameTitle,
    guestActorIds: params.target?.actorId ? { [guestPeerId]: params.target.actorId } : {},
    seatProofs: { [guestPeerId]: seatProof },
    localApi: params.localApi,
  }
}

export function buildManualGuestStartOptions(
  offer: ManualOfferBundle,
  stunOverride?: readonly string[],
): MultiStartOptions {
  return {
    mode: 'manual',
    isHost: false,
    localPeerId: offer.peerId,
    token: offer.seatProof,
    hostPeerId: offer.hostPeerId,
    guestPeerIds: [offer.peerId],
    roomCode: offer.roomId,
    websocketUrl: '',
    stunUrls: stunOverride ?? offer.stunUrls,
    gameKey: offer.gameKey,
    gameTitle: offer.gameTitle,
    assignedActorId: offer.actorId,
    seatProofs: { [offer.peerId]: offer.seatProof },
  }
}

export function omitRecordKey<T>(record: Record<string, T>, key: string): Record<string, T> {
  if (!(key in record)) return record
  const next = { ...record }
  delete next[key]
  return next
}

export interface RelayStatusPoller {
  start: () => void
  refresh: () => void
  stop: () => void
}

export function createRelayStatusPoller(
  readStatuses: () => RelaySocketStatus[],
  onUpdate: (statuses: RelaySocketStatus[]) => void,
  intervalMs = RELAY_POLL_INTERVAL_MS,
): RelayStatusPoller {
  let timer: ReturnType<typeof globalThis.setInterval> | null = null
  const earlyTimers: Array<ReturnType<typeof globalThis.setTimeout>> = []

  function refresh() {
    onUpdate(readStatuses())
  }

  function stop() {
    if (timer !== null) {
      globalThis.clearInterval(timer)
      timer = null
    }
    for (const handle of earlyTimers.splice(0)) {
      globalThis.clearTimeout(handle)
    }
  }

  function start() {
    stop()
    refresh()
    // Fast initial samples so TLS handshake completions update UI within <1s instead of waiting 2s.
    earlyTimers.push(
      globalThis.setTimeout(refresh, 350),
      globalThis.setTimeout(refresh, 900),
    )
    timer = globalThis.setInterval(refresh, Math.max(250, intervalMs))
  }

  return { start, refresh, stop }
}

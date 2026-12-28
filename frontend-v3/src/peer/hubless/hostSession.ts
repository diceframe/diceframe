import type { PeerLocalApiExecutor } from '@/peer/game/bridge'
import { encodeHublessInvite, randomToken, type EncodedHublessInvite } from '@/peer/hubless/inviteFormats'
import { selectHealthyRelays, type RelaySelectionResult, type SelectHealthyRelaysOptions } from '@/peer/hubless/relayProbe'
import {
  HUBLESS_INSECURE_CONTEXT,
  isHublessSecureContextAvailable,
  type HublessRoomFactory,
} from '@/peer/hubless/trysteroAdapter'
import type { PeerInviteTarget } from '@/peer/inviteCode'
import type { MultiStartOptions, RelaySelectionMode } from '@/peer/store/peerSessionStorage'

export interface HublessHostParams {
  gameKey: string
  gameTitle?: string
  targets: readonly PeerInviteTarget[]
  stunUrls: readonly string[]
  iceServers?: readonly RTCIceServer[]
  relayUrls?: readonly string[]
  excludeRelays?: readonly string[]
  experimentalScale?: boolean
  roomFactory?: HublessRoomFactory
  relayProber?: (options: SelectHealthyRelaysOptions) => Promise<RelaySelectionResult>
  localApi: PeerLocalApiExecutor
}

export async function prepareHublessHostSession(
  params: HublessHostParams,
  ttlMs: number,
  signal: AbortSignal,
): Promise<MultiStartOptions & { hublessInvites: EncodedHublessInvite[] }> {
  if (!params.roomFactory && !isHublessSecureContextAvailable()) {
    throw new Error(HUBLESS_INSECURE_CONTEXT)
  }

  let relayUrls = params.relayUrls?.length ? [...params.relayUrls] : undefined
  let relaySelectionMode: RelaySelectionMode = relayUrls?.length ? 'custom' : 'default'

  if (!relayUrls?.length && (!params.roomFactory || params.relayProber)) {
    const prober = params.relayProber ?? selectHealthyRelays
    const selected = await prober({ excludeRelays: params.excludeRelays, signal })
    signal.throwIfAborted()
    if (!selected.relays.length) throw new Error('all_relays_unreachable')
    relayUrls = selected.relays
    relaySelectionMode = 'auto'
  }

  const roomId = randomToken(18)
  const roomSecret = randomToken(24)
  const hostPeerId = `h_${randomToken(12)}`
  const expiresAt = new Date(Date.now() + ttlMs).toISOString()
  const guestActorIds: Record<string, string> = {}
  const seatProofs: Record<string, string> = {}
  const invites = params.targets.map(({ actorId, actorName }) => {
    const peerId = `p_${randomToken(12)}`
    const seatProof = randomToken(18)
    seatProofs[peerId] = seatProof
    if (actorId) guestActorIds[peerId] = actorId
    const inviteCode = encodeHublessInvite({
      version: 1,
      mode: 'nostr',
      roomId,
      roomSecret,
      peerId,
      hostPeerId,
      seatProof,
      gameKey: params.gameKey,
      gameTitle: params.gameTitle,
      actorId,
      actorName,
      expiresAt,
      stunUrls: [...params.stunUrls],
      relays: relayUrls,
      experimentalScale: params.experimentalScale,
    })
    return { peerId, seatProof, inviteCode, actorId, actorName, expiresAt }
  })

  return {
    mode: 'hubless',
    isHost: true,
    localPeerId: hostPeerId,
    token: roomSecret,
    hostPeerId,
    guestPeerIds: invites.map(invite => invite.peerId),
    roomCode: roomId,
    websocketUrl: '',
    stunUrls: params.stunUrls,
    iceServers: params.iceServers,
    gameKey: params.gameKey,
    gameTitle: params.gameTitle,
    guestActorIds,
    seatProofs,
    roomSecret,
    relayUrls,
    relaySelectionMode,
    experimentalScale: params.experimentalScale,
    hublessInvites: invites,
    hublessRoomFactory: params.roomFactory,
    localApi: params.localApi,
  }
}

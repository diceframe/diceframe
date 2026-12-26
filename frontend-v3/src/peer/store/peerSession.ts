import { computed, markRaw, ref } from 'vue'
import { defineStore } from 'pinia'
import { apiBlob } from '@/api/client'
import {
  PeerHostGameBridge,
  PeerRemoteGameClient,
  setActivePeerGameClient,
  type PeerLocalApiExecutor,
} from '@/peer/game/bridge'
import { PeerHostEventRelay } from '@/peer/game/PeerHostEventRelay'
import type { PeerCapabilityGroup } from '@/peer/game/operationRegistry'
import {
  encodeHublessInvite,
  randomToken,
  type EncodedHublessInvite,
  type HublessPeerInvite,
  type ManualAnswerBundle,
  type ManualOfferBundle,
} from '@/peer/hubless/inviteFormats'
import type { PeerInviteTarget } from '@/peer/inviteCode'
import type { PeerConnectionState } from '@/peer/protocol/signaling'
import {
  MultiPeerConnectionSession,
  type PeerSignalingMode,
} from '@/peer/session/MultiPeerConnectionSession'
import {
  clearPersistedPeerSession,
  readPersistedPeerSession,
  writePersistedPeerSession,
  type MultiStartOptions,
} from '@/peer/store/peerSessionStorage'

const DEFAULT_HUBLESS_TTL_MS = 4 * 60 * 60 * 1000

async function defaultBinaryExecutor(path: string): Promise<{ blob: Blob; contentType: string }> {
  const res = await apiBlob(path)
  const blob = await res.blob()
  return { blob, contentType: res.headers.get('Content-Type') || blob.type || '' }
}

export const usePeerSessionStore = defineStore('peer-session', () => {
  const state = ref<PeerConnectionState>('idle')
  const stateDetail = ref('')
  const mode = ref<PeerSignalingMode>('hub')
  const roomCode = ref('')
  const peerStates = ref<Record<string, PeerConnectionState>>({})
  const peerDetails = ref<Record<string, string>>({})
  const gameKey = ref('')
  const gameTitle = ref('')
  const isHost = ref(false)
  const actorId = ref('')
  const negotiatedCapabilities = ref<PeerCapabilityGroup[]>([])
  const hublessInvites = ref<EncodedHublessInvite[]>([])

  let session: MultiPeerConnectionSession | null = null
  let remoteGameClient: PeerRemoteGameClient | null = null
  let hostEventRelay: PeerHostEventRelay | null = null
  let activeHostBridge: PeerHostGameBridge | null = null

  const connected = computed(() => state.value === 'connected')

  function updateState(next: PeerConnectionState, detail = ''): void {
    state.value = next
    stateDetail.value = detail
  }

  function stop(): void {
    setActivePeerGameClient(null)
    remoteGameClient = null
    hostEventRelay?.closeAll()
    hostEventRelay = null
    activeHostBridge = null
    session?.close()
    session = null
    if (state.value !== 'idle') updateState('closed')
    peerStates.value = {}
    peerDetails.value = {}
    gameKey.value = ''
    gameTitle.value = ''
    isHost.value = false
    actorId.value = ''
    negotiatedCapabilities.value = []
    hublessInvites.value = []
  }

  function reset(): void {
    stop()
    clearPersistedPeerSession()
    state.value = 'idle'
    stateDetail.value = ''
    roomCode.value = ''
  }

  function startMulti(options: MultiStartOptions, localApi?: PeerLocalApiExecutor): void {
    stop()
    const executor = localApi ?? options.localApi
    const effectiveMode: PeerSignalingMode = options.mode ?? 'hub'
    const persistedOptions: MultiStartOptions = {
      ...options,
      mode: effectiveMode,
      guestActorIds: { ...(options.guestActorIds || {}) },
      boundActorIds: { ...(options.boundActorIds || {}) },
      seatProofs: options.seatProofs ? { ...options.seatProofs } : undefined,
    }
    mode.value = effectiveMode
    roomCode.value = options.roomCode
    gameKey.value = options.gameKey
    gameTitle.value = options.gameTitle || ''
    isHost.value = options.isHost
    peerStates.value = Object.fromEntries(
      (options.isHost ? options.guestPeerIds : [options.hostPeerId])
        .map(peerId => [peerId, 'waiting' as PeerConnectionState]),
    )
    peerDetails.value = {}

    const hostBridge = options.isHost
      ? new PeerHostGameBridge(
          options.gameKey,
          requiredLocalApi(executor),
          () => { session?.notifyGameChanged() },
          persistedOptions.guestActorIds,
          persistedOptions.boundActorIds,
          (peerId, nextActorId) => {
            persistedOptions.boundActorIds = {
              ...(persistedOptions.boundActorIds || {}),
              [peerId]: nextActorId,
            }
            writePersistedPeerSession(persistedOptions)
            hostEventRelay?.watchSeat(peerId, nextActorId)
          },
          defaultBinaryExecutor,
        )
      : null
    activeHostBridge = hostBridge ? markRaw(hostBridge) : null

    const next = new MultiPeerConnectionSession({
      ...persistedOptions,
      gameKey: options.gameKey,
      onState: updateState,
      onPeerState(peerId, peerState, detail = '') {
        peerStates.value = { ...peerStates.value, [peerId]: peerState }
        peerDetails.value = { ...peerDetails.value, [peerId]: detail }
        if (options.isHost) {
          if (peerState === 'connected') {
            const bound = hostBridge?.boundActorId(peerId)
            if (bound) hostEventRelay?.watchSeat(peerId, bound)
          } else if (peerState === 'closed' || peerState === 'error') {
            hostEventRelay?.unwatchPeer(peerId)
          }
        }
      },
      onPeerCapabilities(_peerId, caps, protoVersion) {
        negotiatedCapabilities.value = [...caps]
        remoteGameClient?.setNegotiatedCapabilities(caps, protoVersion)
      },
      onGameRequest: hostBridge
        ? (peerId, operation, payload) => hostBridge.handle(peerId, operation, payload)
        : undefined,
      onGameEvent(event) {
        remoteGameClient?.notifyStateChanged(event)
      },
    })
    session = markRaw(next)
    if (options.isHost) {
      hostEventRelay = markRaw(new PeerHostEventRelay(
        options.gameKey,
        requiredLocalApi(executor),
        (peerId, event) => { session?.sendGameEvent(peerId, event) },
      ))
    } else {
      remoteGameClient = markRaw(new PeerRemoteGameClient(
        next,
        options.hostPeerId,
        options.gameKey,
        options.assignedActorId,
      ))
      actorId.value = remoteGameClient.userId
      setActivePeerGameClient(remoteGameClient)
    }
    writePersistedPeerSession(persistedOptions)
    next.connect()
  }

  function startHublessHost(params: {
    gameKey: string
    gameTitle?: string
    targets: readonly PeerInviteTarget[]
    stunUrls: readonly string[]
    iceServers?: readonly RTCIceServer[]
    relayUrls?: readonly string[]
    experimentalScale?: boolean
    localApi: PeerLocalApiExecutor
  }): EncodedHublessInvite[] {
    const roomId = randomToken(18)
    const roomSecret = randomToken(24)
    const hostPeerId = `h_${randomToken(12)}`
    const expiresAt = new Date(Date.now() + DEFAULT_HUBLESS_TTL_MS).toISOString()
    const guestPeerIds: string[] = []
    const guestActorIds: Record<string, string> = {}
    const seatProofs: Record<string, string> = {}
    const invites: EncodedHublessInvite[] = []

    for (const target of params.targets) {
      const peerId = `p_${randomToken(12)}`
      const seatProof = randomToken(18)
      guestPeerIds.push(peerId)
      seatProofs[peerId] = seatProof
      if (target.actorId) guestActorIds[peerId] = target.actorId
      const code = encodeHublessInvite({
        version: 1,
        mode: 'nostr',
        roomId,
        roomSecret,
        peerId,
        hostPeerId,
        seatProof,
        gameKey: params.gameKey,
        gameTitle: params.gameTitle,
        actorId: target.actorId,
        actorName: target.actorName,
        expiresAt,
        stunUrls: [...params.stunUrls],
        relays: params.relayUrls ? [...params.relayUrls] : undefined,
        experimentalScale: params.experimentalScale,
      })
      invites.push({ peerId, seatProof, inviteCode: code, actorId: target.actorId, actorName: target.actorName, expiresAt })
    }

    startMulti({
      mode: 'hubless',
      isHost: true,
      localPeerId: hostPeerId,
      token: roomSecret,
      hostPeerId,
      guestPeerIds,
      roomCode: roomId,
      websocketUrl: '',
      stunUrls: params.stunUrls,
      iceServers: params.iceServers,
      gameKey: params.gameKey,
      gameTitle: params.gameTitle,
      guestActorIds,
      seatProofs,
      roomSecret,
      relayUrls: params.relayUrls ? [...params.relayUrls] : undefined,
      experimentalScale: params.experimentalScale,
      localApi: params.localApi,
    })
    hublessInvites.value = invites
    return invites
  }

  function joinHublessGuest(invite: HublessPeerInvite, stunOverride?: readonly string[]): void {
    startMulti({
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
    })
  }

  async function createManualHostOffer(params: {
    gameKey: string
    gameTitle?: string
    target?: PeerInviteTarget
    stunUrls: readonly string[]
    iceServers?: readonly RTCIceServer[]
    localApi: PeerLocalApiExecutor
  }): Promise<{ peerId: string; offerCode: string; expiresAt: string }> {
    const roomId = randomToken(16)
    const hostPeerId = `h_${randomToken(12)}`
    const guestPeerId = `p_${randomToken(12)}`
    const seatProof = randomToken(18)
    const expiresAt = new Date(Date.now() + DEFAULT_HUBLESS_TTL_MS).toISOString()
    startMulti({
      mode: 'manual',
      isHost: true,
      localPeerId: hostPeerId,
      token: seatProof,
      hostPeerId,
      guestPeerIds: [guestPeerId],
      roomCode: roomId,
      websocketUrl: '',
      stunUrls: params.stunUrls,
      iceServers: params.iceServers,
      gameKey: params.gameKey,
      gameTitle: params.gameTitle,
      guestActorIds: params.target?.actorId ? { [guestPeerId]: params.target.actorId } : {},
      seatProofs: { [guestPeerId]: seatProof },
      localApi: params.localApi,
    })
    if (!session) throw new Error('manual_session_failed')
    const offerCode = await session.createManualOfferForPeer(guestPeerId, {
      roomId,
      seatProof,
      gameKey: params.gameKey,
      gameTitle: params.gameTitle,
      actorId: params.target?.actorId,
      actorName: params.target?.actorName,
      expiresAt,
    })
    return { peerId: guestPeerId, offerCode, expiresAt }
  }

  async function acceptManualGuestOffer(offer: ManualOfferBundle, stunOverride?: readonly string[]): Promise<string> {
    startMulti({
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
    })
    if (!session) throw new Error('manual_session_failed')
    return session.acceptManualOffer(offer)
  }

  async function acceptManualHostAnswer(answer: ManualAnswerBundle): Promise<void> {
    if (!session || !isHost.value || mode.value !== 'manual') throw new Error('manual_host_session_missing')
    await session.acceptManualAnswer(answer)
  }

  function revokePeer(peerId: string): void {
    hostEventRelay?.unwatchPeer(peerId)
    session?.disconnectPeer(peerId, 'seat_revoked')
    hublessInvites.value = hublessInvites.value.filter(inv => inv.peerId !== peerId)
  }

  function restore(localApi: PeerLocalApiExecutor): boolean {
    const saved = readPersistedPeerSession()
    if (!saved || session) return false
    startMulti({ ...saved, localApi }, localApi)
    return true
  }

  async function rebindIdentity(): Promise<boolean> {
    if (!remoteGameClient) return false
    const rebound = await remoteGameClient.rebindIdentity()
    actorId.value = rebound ? remoteGameClient.userId : ''
    return rebound
  }

  function hasPersistedSession(): boolean {
    return readPersistedPeerSession() !== null
  }

  function activeBridge(): PeerHostGameBridge | null {
    return activeHostBridge
  }

  return {
    state, stateDetail, mode, roomCode, peerStates, peerDetails, gameKey, gameTitle,
    isHost, actorId, connected, negotiatedCapabilities, hublessInvites,
    updateState, startMulti, startHublessHost, joinHublessGuest,
    createManualHostOffer, acceptManualGuestOffer, acceptManualHostAnswer,
    revokePeer, stop, reset, restore, rebindIdentity, hasPersistedSession, activeBridge,
  }
})

function requiredLocalApi(value: PeerLocalApiExecutor | undefined): PeerLocalApiExecutor {
  if (!value) throw new Error('host_game_api_required')
  return value
}

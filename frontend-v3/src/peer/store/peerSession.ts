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
  randomToken,
  type EncodedHublessInvite,
  type HublessPeerInvite,
  type ManualAnswerBundle,
  type ManualOfferBundle,
} from '@/peer/hubless/inviteFormats'
import {
  prepareHublessHostPlan,
  type RelaySelectionResult,
  type SelectHealthyRelaysOptions,
} from '@/peer/hubless/relayProbe'
import type { HublessRoomFactory } from '@/peer/hubless/trysteroAdapter'
import type { PeerInviteTarget } from '@/peer/inviteCode'
import type { PeerConnectionState } from '@/peer/protocol/signaling'
import {
  MultiPeerConnectionSession,
  type PeerSignalingMode,
} from '@/peer/session/MultiPeerConnectionSession'
import {
  clearPersistedPeerSession,
  readPersistedPeerSession,
  scrubPeerFromPersistedOptions,
  writePersistedPeerSession,
  type MultiStartOptions,
  type PersistedPeerSession,
} from '@/peer/store/peerSessionStorage'

const DEFAULT_HUBLESS_TTL_MS = 4 * 60 * 60 * 1000

export interface ActiveManualSeat {
  peerId: string
  actorId?: string
  actorName?: string
  offerCode: string
  expiresAt: string
}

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
  const assignedActorId = ref('')
  const negotiatedCapabilities = ref<PeerCapabilityGroup[]>([])
  const hublessInvites = ref<EncodedHublessInvite[]>([])
  const manualSeats = ref<ActiveManualSeat[]>([])
  const activeRelays = ref<string[]>([])
  const lastRelays = ref<string[]>([])
  const relaySelectionMode = ref<'auto' | 'custom' | 'default'>('default')

  let session: MultiPeerConnectionSession | null = null
  let remoteGameClient: PeerRemoteGameClient | null = null
  let hostEventRelay: PeerHostEventRelay | null = null
  let activeHostBridge: PeerHostGameBridge | null = null
  let activePersistedOptions: MultiStartOptions | null = null

  const connected = computed(() => state.value === 'connected')

  function updateState(next: PeerConnectionState, detail = ''): void {
    state.value = next
    stateDetail.value = detail
    if (next === 'error' || next === 'closed') {
      hublessInvites.value = []
    }
  }

  function stop(): void {
    setActivePeerGameClient(null)
    remoteGameClient = null
    hostEventRelay?.closeAll()
    hostEventRelay = null
    activeHostBridge = null
    activePersistedOptions = null
    session?.close()
    session = null
    if (state.value !== 'idle') updateState('closed')
    peerStates.value = {}
    peerDetails.value = {}
    gameKey.value = ''
    gameTitle.value = ''
    isHost.value = false
    actorId.value = ''
    assignedActorId.value = ''
    negotiatedCapabilities.value = []
    hublessInvites.value = []
    manualSeats.value = []
    activeRelays.value = []
    relaySelectionMode.value = 'default'
  }

  function reset(): void {
    stop()
    clearPersistedPeerSession()
    lastRelays.value = []
    state.value = 'idle'
    stateDetail.value = ''
    roomCode.value = ''
  }

  function startMulti(options: MultiStartOptions, localApi?: PeerLocalApiExecutor): Promise<void> {
    stop()
    const executor = localApi ?? options.localApi
    const effectiveMode: PeerSignalingMode = options.mode ?? 'hub'
    const persistedOptions: MultiStartOptions = {
      ...options,
      mode: effectiveMode,
      guestPeerIds: [...options.guestPeerIds],
      guestActorIds: { ...(options.guestActorIds || {}) },
      boundActorIds: { ...(options.boundActorIds || {}) },
      seatProofs: options.seatProofs ? { ...options.seatProofs } : undefined,
      hublessInvites: options.hublessInvites ? [...options.hublessInvites] : undefined,
    }
    activePersistedOptions = effectiveMode === 'manual' ? null : persistedOptions
    mode.value = effectiveMode
    roomCode.value = options.roomCode
    gameKey.value = options.gameKey
    gameTitle.value = options.gameTitle || ''
    isHost.value = options.isHost
    assignedActorId.value = options.assignedActorId || ''
    peerStates.value = Object.fromEntries(
      (options.isHost ? options.guestPeerIds : [options.hostPeerId])
        .map(peerId => [peerId, 'waiting' as PeerConnectionState]),
    )
    peerDetails.value = {}
    hublessInvites.value = options.hublessInvites ? [...options.hublessInvites] : []
    activeRelays.value = options.relayUrls?.length ? [...options.relayUrls] : []
    if (options.relayUrls?.length) lastRelays.value = [...options.relayUrls]
    relaySelectionMode.value = options.relayUrls?.length ? 'auto' : 'default'

    let hostBridge: PeerHostGameBridge | null = null
    hostBridge = options.isHost
      ? new PeerHostGameBridge(
          options.gameKey,
          requiredLocalApi(executor),
          () => { session?.notifyGameChanged() },
          persistedOptions.guestActorIds,
          persistedOptions.boundActorIds,
          (peerId, nextActorId) => {
            // Manual offers can add seats after startup. Only the live session owns membership.
            if (activeHostBridge !== hostBridge || !session?.hasActiveGuest(peerId)) return
            hostEventRelay?.watchSeat(peerId, nextActorId)
            if (!activePersistedOptions) return
            activePersistedOptions = {
              ...activePersistedOptions,
              boundActorIds: {
                ...(activePersistedOptions.boundActorIds || {}),
                [peerId]: nextActorId,
              },
            }
            writePersistedPeerSession(activePersistedOptions)
          },
          defaultBinaryExecutor,
        )
      : null
    activeHostBridge = hostBridge ? markRaw(hostBridge) : null

    const next = new MultiPeerConnectionSession({
      ...persistedOptions,
      gameKey: options.gameKey,
      onState(nextState, detail = '') {
        if (session && session !== next) return
        updateState(nextState, detail)
      },
      onPeerState(peerId, peerState, detail = '') {
        if (session && session !== next) return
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
        if (session && session !== next) return
        negotiatedCapabilities.value = [...caps]
        remoteGameClient?.setNegotiatedCapabilities(caps, protoVersion)
      },
      onGameRequest: hostBridge
        ? (peerId, operation, payload) => hostBridge.handle(peerId, operation, payload)
        : undefined,
      onGameEvent(event) {
        if (session && session !== next) return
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
    return next.connect().catch((err) => {
      if (session === next) {
        const detail = err instanceof Error ? err.message : 'hubless_discovery_failed'
        stop()
        clearPersistedPeerSession()
        updateState('error', detail)
      }
      throw err
    })
  }

  async function startHublessHost(params: {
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
  }): Promise<EncodedHublessInvite[]> {
    const plan = await prepareHublessHostPlan({
      gameKey: params.gameKey,
      gameTitle: params.gameTitle,
      targets: params.targets,
      stunUrls: params.stunUrls,
      ttlMs: DEFAULT_HUBLESS_TTL_MS,
      relayUrls: params.relayUrls,
      excludeRelays: params.excludeRelays,
      experimentalScale: params.experimentalScale,
      shouldProbe: !params.roomFactory || Boolean(params.relayProber),
      relayProber: params.relayProber,
    })

    await startMulti({
      mode: 'hubless',
      isHost: true,
      localPeerId: plan.hostPeerId,
      token: plan.roomSecret,
      hostPeerId: plan.hostPeerId,
      guestPeerIds: plan.guestPeerIds,
      roomCode: plan.roomId,
      websocketUrl: '',
      stunUrls: params.stunUrls,
      iceServers: params.iceServers,
      gameKey: params.gameKey,
      gameTitle: params.gameTitle,
      guestActorIds: plan.guestActorIds,
      seatProofs: plan.seatProofs,
      roomSecret: plan.roomSecret,
      relayUrls: plan.resolvedRelays ? [...plan.resolvedRelays] : undefined,
      experimentalScale: params.experimentalScale,
      hublessInvites: plan.invites,
      hublessRoomFactory: params.roomFactory,
      localApi: params.localApi,
    })
    hublessInvites.value = plan.invites
    activeRelays.value = plan.resolvedRelays ? [...plan.resolvedRelays] : []
    relaySelectionMode.value = plan.selectionMode
    return plan.invites
  }

  function joinHublessGuest(
    invite: HublessPeerInvite,
    stunOverride?: readonly string[],
    roomFactory?: HublessRoomFactory,
  ): Promise<void> {
    return startMulti({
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
    const guestPeerId = `p_${randomToken(12)}`
    const seatProof = randomToken(18)
    const expiresAt = new Date(Date.now() + DEFAULT_HUBLESS_TTL_MS).toISOString()

    // Reuse an existing manual host session for this game so inviting a 2nd player
    // never drops already connected peers.
    const canReuseManualHost = Boolean(
      session
      && isHost.value
      && mode.value === 'manual'
      && gameKey.value === params.gameKey
      && state.value !== 'closed'
      && state.value !== 'error',
    )

    let activeRoomId = roomCode.value
    if (canReuseManualHost && session) {
      session.addGuestPeer(guestPeerId, seatProof)
      if (params.target?.actorId) activeHostBridge?.assignPeerActor(guestPeerId, params.target.actorId)
    } else {
      activeRoomId = randomToken(16)
      const hostPeerId = `h_${randomToken(12)}`
      await startMulti({
        mode: 'manual',
        isHost: true,
        localPeerId: hostPeerId,
        token: seatProof,
        hostPeerId,
        guestPeerIds: [guestPeerId],
        roomCode: activeRoomId,
        websocketUrl: '',
        stunUrls: params.stunUrls,
        iceServers: params.iceServers,
        gameKey: params.gameKey,
        gameTitle: params.gameTitle,
        guestActorIds: params.target?.actorId ? { [guestPeerId]: params.target.actorId } : {},
        seatProofs: { [guestPeerId]: seatProof },
        localApi: params.localApi,
      })
    }
    if (!session) throw new Error('manual_session_failed')
    const offerCode = await session.createManualOfferForPeer(guestPeerId, {
      roomId: activeRoomId,
      seatProof,
      gameKey: params.gameKey,
      gameTitle: params.gameTitle,
      actorId: params.target?.actorId,
      actorName: params.target?.actorName,
      expiresAt,
    })
    manualSeats.value = [
      ...manualSeats.value.filter(seat => seat.peerId !== guestPeerId),
      {
        peerId: guestPeerId,
        actorId: params.target?.actorId,
        actorName: params.target?.actorName,
        offerCode,
        expiresAt,
      },
    ]
    return { peerId: guestPeerId, offerCode, expiresAt }
  }

  async function acceptManualGuestOffer(offer: ManualOfferBundle, stunOverride?: readonly string[]): Promise<string> {
    await startMulti({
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
    activeHostBridge?.revokePeer(peerId)
    session?.disconnectPeer(peerId, 'seat_revoked')
    hublessInvites.value = hublessInvites.value.filter(inv => inv.peerId !== peerId)
    manualSeats.value = manualSeats.value.filter(seat => seat.peerId !== peerId)
    if (peerId in peerStates.value) {
      const nextStates = { ...peerStates.value }
      delete nextStates[peerId]
      peerStates.value = nextStates
    }
    if (peerId in peerDetails.value) {
      const nextDetails = { ...peerDetails.value }
      delete nextDetails[peerId]
      peerDetails.value = nextDetails
    }
    if (activePersistedOptions) {
      activePersistedOptions = scrubPeerFromPersistedOptions(activePersistedOptions, peerId)
      if (activePersistedOptions.guestPeerIds.length > 0) {
        writePersistedPeerSession(activePersistedOptions)
      } else {
        clearPersistedPeerSession()
      }
    }
  }

  function restore(localApi: PeerLocalApiExecutor, roomFactory?: HublessRoomFactory): boolean {
    const saved = readPersistedPeerSession()
    if (!saved || session) return false
    void startMulti({ ...saved, localApi, hublessRoomFactory: roomFactory }, localApi).catch(() => undefined)
    return true
  }

  function peekPersistedSession(): PersistedPeerSession | null {
    return readPersistedPeerSession()
  }

  async function rebindIdentity(): Promise<boolean> {
    if (!remoteGameClient) return false
    const rebound = await remoteGameClient.rebindIdentity()
    actorId.value = rebound ? remoteGameClient.userId : ''
    return rebound
  }

  function syncClientActor(): void {
    actorId.value = remoteGameClient?.userId || ''
  }

  function hasPersistedSession(): boolean {
    return readPersistedPeerSession() !== null
  }

  function activeBridge(): PeerHostGameBridge | null {
    return activeHostBridge
  }

  return {
    state, stateDetail, mode, roomCode, peerStates, peerDetails, gameKey, gameTitle,
    isHost, actorId, assignedActorId, connected, negotiatedCapabilities, hublessInvites, manualSeats,
    activeRelays, lastRelays, relaySelectionMode,
    updateState, startMulti, startHublessHost, joinHublessGuest,
    createManualHostOffer, acceptManualGuestOffer, acceptManualHostAnswer,
    revokePeer, stop, reset, restore, peekPersistedSession, rebindIdentity, syncClientActor,
    hasPersistedSession, activeBridge,
  }
})

function requiredLocalApi(value: PeerLocalApiExecutor | undefined): PeerLocalApiExecutor {
  if (!value) throw new Error('host_game_api_required')
  return value
}

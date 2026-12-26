import { computed, markRaw, ref } from 'vue'
import { defineStore } from 'pinia'
import { PeerHostGameBridge, PeerRemoteGameClient, setActivePeerGameClient, type PeerLocalApiExecutor } from '@/peer/game/bridge'
import { PeerHostEventRelay } from '@/peer/game/PeerHostEventRelay'
import type { PeerCapabilityGroup } from '@/peer/game/operationRegistry'
import { randomToken, type EncodedHublessInvite, type HublessPeerInvite, type ManualAnswerBundle, type ManualOfferBundle } from '@/peer/hubless/inviteFormats'
import { prepareHublessHostSession, type HublessHostParams } from '@/peer/hubless/hostSession'
import type { HublessDiagnosticEvent, HublessRoomFactory, RelaySocketsProvider, RelaySocketStatus } from '@/peer/hubless/trysteroAdapter'
import type { PeerConnectionState } from '@/peer/protocol/signaling'
import { MultiPeerConnectionSession, type PeerSignalingMode } from '@/peer/session/MultiPeerConnectionSession'
import {
  clearPersistedPeerSession, readPersistedPeerSession, scrubPeerFromPersistedOptions, writePersistedPeerSession,
  type MultiStartOptions, type RelaySelectionMode, type PersistedPeerSession,
} from '@/peer/store/peerSessionStorage'
import {
  buildHublessGuestStartOptions, buildManualGuestStartOptions, buildManualHostStartOptions,
  cloneMultiStartOptions, createRelayStatusPoller, defaultBinaryExecutor, omitRecordKey, requiredLocalApi,
  type ActiveManualSeat, type ManualHostOfferParams, type StartMultiBehavior,
} from '@/peer/store/peerSessionHelpers'

export type { ActiveManualSeat, StartMultiBehavior }

const DEFAULT_HUBLESS_TTL_MS = 4 * 60 * 60 * 1000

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
  const relaySelectionMode = ref<RelaySelectionMode>('default')
  const relayStatuses = ref<RelaySocketStatus[]>([])
  const diagnostic = ref<HublessDiagnosticEvent | null>(null)
  const pendingHostRestore = ref<PersistedPeerSession | null>(null)
  const restoringHost = ref(false)
  const errorGameKey = ref('')

  let session: MultiPeerConnectionSession | null = null
  let sessionSeq = 0
  let remoteGameClient: PeerRemoteGameClient | null = null
  let hostEventRelay: PeerHostEventRelay | null = null
  let activeHostBridge: PeerHostGameBridge | null = null
  let activePersistedOptions: MultiStartOptions | null = null
  let pendingHostProbe: AbortController | null = null
  let lastHublessHostNetwork: Pick<MultiStartOptions,
    'gameKey' | 'relaySelectionMode' | 'stunUrls' | 'relayUrls' | 'iceServers' | 'experimentalScale'
  > | null = null

  const relayPoller = createRelayStatusPoller(
    () => (session ? session.getRelayStatuses() : []),
    (statuses) => { relayStatuses.value = statuses },
  )

  const connected = computed(() => state.value === 'connected')
  const connectedRelayCount = computed(() => relayStatuses.value.filter(item => item.state === 'open').length)
  const getHublessHostNetwork = (key: string) => (lastHublessHostNetwork?.gameKey === key ? lastHublessHostNetwork : null)
  const cancelHublessHostPreparation = () => { pendingHostProbe?.abort(); pendingHostProbe = null }
  const updateState = (next: PeerConnectionState, detail = '') => {
    state.value = next
    stateDetail.value = detail
    if (next === 'error' || next === 'closed') hublessInvites.value = []
  }

  function releaseDeadRuntime(): void {
    relayPoller.stop()
    setActivePeerGameClient(null)
    remoteGameClient = null
    hostEventRelay?.closeAll()
    hostEventRelay = null
    activeHostBridge = null
    activePersistedOptions = null
    session = null
    restoringHost.value = false
    peerStates.value = Object.fromEntries(Object.keys(peerStates.value).map(id => [id, 'closed' as PeerConnectionState]))
    if (relayStatuses.value.length) relayStatuses.value = relayStatuses.value.map(item => ({ ...item, state: 'closed' }))
  }

  function stop(): void {
    sessionSeq += 1
    cancelHublessHostPreparation()
    session?.close()
    releaseDeadRuntime()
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
    relayStatuses.value = []
    diagnostic.value = null
    relaySelectionMode.value = 'default'
  }

  function reset(): void {
    stop()
    clearPersistedPeerSession()
    pendingHostRestore.value = null
    restoringHost.value = false
    errorGameKey.value = ''
    lastRelays.value = []
    lastHublessHostNetwork = null
    state.value = 'idle'
    stateDetail.value = ''
    roomCode.value = ''
  }

  function startMulti(
    options: MultiStartOptions,
    localApi?: PeerLocalApiExecutor,
    behavior: StartMultiBehavior = {},
  ): Promise<void> {
    const preservePersisted = Boolean(behavior.preservePersistedOnError)
    stop()
    const mySeq = ++sessionSeq
    errorGameKey.value = ''
    if (preservePersisted && options.isHost) {
      restoringHost.value = true
    } else {
      pendingHostRestore.value = null
      restoringHost.value = false
    }
    const executor = localApi ?? options.localApi
    const effectiveMode: PeerSignalingMode = options.mode ?? 'hub'
    const persistedOptions = cloneMultiStartOptions(options, effectiveMode)
    activePersistedOptions = effectiveMode === 'manual' ? null : persistedOptions
    let connectSettled = false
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
    // Legacy saved rooms with explicit relays may be private rooms. Keep those URLs.
    relaySelectionMode.value = options.relaySelectionMode ?? (options.relayUrls?.length ? 'custom' : 'default')
    if (options.isHost && effectiveMode === 'hubless') {
      lastHublessHostNetwork = {
        gameKey: options.gameKey,
        relaySelectionMode: relaySelectionMode.value,
        stunUrls: [...options.stunUrls],
        relayUrls: options.relayUrls?.slice(),
        iceServers: options.iceServers,
        experimentalScale: options.experimentalScale,
      }
    }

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
      relaySocketsProvider: behavior.relaySocketsProvider,
      onState(nextState, detail = '') {
        if (mySeq !== sessionSeq) return
        updateState(nextState, detail)
        if (nextState === 'closed') {
          relayPoller.stop()
          return
        }
        if (nextState === 'error') {
          errorGameKey.value = options.gameKey
          releaseDeadRuntime()
          if (connectSettled && options.isHost && effectiveMode !== 'manual') {
            pendingHostRestore.value = readPersistedPeerSession()
          } else if (!options.isHost && (detail === 'seat_revoked' || detail === 'invalid_seat_proof')) {
            clearPersistedPeerSession()
          }
        }
      },
      onPeerState(peerId, peerState, detail = '') {
        if (mySeq !== sessionSeq) return
        peerStates.value = { ...peerStates.value, [peerId]: peerState }
        peerDetails.value = { ...peerDetails.value, [peerId]: detail }
        if (peerState === 'connected') diagnostic.value = null
        if (options.isHost) {
          if (peerState === 'connected') {
            const bound = hostBridge?.boundActorId(peerId)
            if (bound) hostEventRelay?.watchSeat(peerId, bound)
          } else if (peerState === 'closed' || peerState === 'error') {
            hostEventRelay?.unwatchPeer(peerId)
          }
        }
      },
      onDiagnostic(event) {
        if (mySeq !== sessionSeq) return
        diagnostic.value = event
      },
      onPeerCapabilities(_peerId, caps, protoVersion) {
        if (mySeq !== sessionSeq) return
        negotiatedCapabilities.value = [...caps]
        remoteGameClient?.setNegotiatedCapabilities(caps, protoVersion)
      },
      onGameRequest: hostBridge
        ? (peerId, operation, payload) => hostBridge.handle(peerId, operation, payload)
        : undefined,
      onGameEvent(event) {
        if (mySeq !== sessionSeq) return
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
    if (!preservePersisted) writePersistedPeerSession(persistedOptions)
    let connectPromise: Promise<void>
    try {
      connectPromise = next.connect()
    } catch (syncErr) {
      connectPromise = Promise.reject(syncErr)
    }
    return connectPromise.then(() => {
      if (mySeq !== sessionSeq || state.value === 'error' || state.value === 'closed') return
      connectSettled = true
      if (preservePersisted) {
        if (activePersistedOptions && activePersistedOptions.guestPeerIds.length > 0) {
          writePersistedPeerSession(activePersistedOptions)
        }
        pendingHostRestore.value = null
        restoringHost.value = false
      }
      if (effectiveMode === 'hubless') relayPoller.start()
    }).catch((err) => {
      if (mySeq === sessionSeq) {
        const detail = err instanceof Error ? err.message : 'hubless_discovery_failed'
        stop()
        errorGameKey.value = options.gameKey
        if (preservePersisted) {
          if (options.isHost) pendingHostRestore.value = readPersistedPeerSession()
        } else {
          clearPersistedPeerSession()
        }
        updateState('error', detail)
        throw err
      }
      throw new DOMException('Session replaced', 'AbortError')
    })
  }

  async function startHublessHost(params: HublessHostParams): Promise<EncodedHublessInvite[]> {
    cancelHublessHostPreparation()
    const preparation = new AbortController()
    pendingHostProbe = preparation
    try {
      const options = await prepareHublessHostSession(params, DEFAULT_HUBLESS_TTL_MS, preparation.signal)
      preparation.signal.throwIfAborted()
      pendingHostProbe = null

      const connecting = startMulti(options)
      const startedSession = session
      await connecting
      if (startedSession !== session) throw new DOMException('Session replaced', 'AbortError')
      return options.hublessInvites
    } finally {
      if (pendingHostProbe === preparation) pendingHostProbe = null
    }
  }

  function joinHublessGuest(
    invite: HublessPeerInvite,
    stunOverride?: readonly string[],
    roomFactory?: HublessRoomFactory,
    relaySocketsProvider?: RelaySocketsProvider,
  ): Promise<void> {
    return startMulti(
      buildHublessGuestStartOptions(invite, stunOverride, roomFactory),
      undefined,
      { relaySocketsProvider },
    )
  }

  async function createManualHostOffer(
    params: ManualHostOfferParams,
  ): Promise<{ peerId: string; offerCode: string; expiresAt: string }> {
    cancelHublessHostPreparation()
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
      await startMulti(buildManualHostStartOptions(params, `h_${randomToken(12)}`, guestPeerId, activeRoomId, seatProof))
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
    }, { stunUrls: params.stunUrls, iceServers: params.iceServers })
    manualSeats.value = [
      ...manualSeats.value.filter(seat => seat.peerId !== guestPeerId),
      { peerId: guestPeerId, actorId: params.target?.actorId, actorName: params.target?.actorName, offerCode, expiresAt },
    ]
    return { peerId: guestPeerId, offerCode, expiresAt }
  }

  async function acceptManualGuestOffer(offer: ManualOfferBundle, stunOverride?: readonly string[]): Promise<string> {
    await startMulti(buildManualGuestStartOptions(offer, stunOverride))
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
    peerStates.value = omitRecordKey(peerStates.value, peerId)
    peerDetails.value = omitRecordKey(peerDetails.value, peerId)
    if (activePersistedOptions) {
      activePersistedOptions = scrubPeerFromPersistedOptions(activePersistedOptions, peerId)
      if (activePersistedOptions.guestPeerIds.length > 0) {
        writePersistedPeerSession(activePersistedOptions)
      } else {
        clearPersistedPeerSession()
        if (isHost.value && mode.value === 'hubless') reset()
      }
    }
  }

  function restore(
    localApi: PeerLocalApiExecutor,
    roomFactory?: HublessRoomFactory,
    relaySocketsProvider?: RelaySocketsProvider,
  ): boolean {
    const saved = readPersistedPeerSession()
    if (!saved || session) return false
    void startMulti(
      { ...saved, localApi, hublessRoomFactory: roomFactory },
      localApi,
      { preservePersistedOnError: true, relaySocketsProvider },
    ).catch(() => undefined)
    return true
  }

  function restoreHostOnStartup(
    localApi: PeerLocalApiExecutor,
    roomFactory?: HublessRoomFactory,
    relaySocketsProvider?: RelaySocketsProvider,
  ): boolean {
    const saved = readPersistedPeerSession()
    if (!saved || !saved.isHost || saved.mode === 'manual') {
      pendingHostRestore.value = null
      restoringHost.value = false
      return false
    }
    if (session || restoringHost.value) return false
    pendingHostRestore.value = saved
    return restore(localApi, roomFactory, relaySocketsProvider)
  }

  function retryHostRestore(
    localApi: PeerLocalApiExecutor,
    roomFactory?: HublessRoomFactory,
    relaySocketsProvider?: RelaySocketsProvider,
  ): boolean {
    if (session && state.value === 'error') stop()
    return restoreHostOnStartup(localApi, roomFactory, relaySocketsProvider)
  }

  const refreshRelayStatuses = () => relayPoller.refresh()
  const peekPersistedSession = (): PersistedPeerSession | null => readPersistedPeerSession()
  const syncClientActor = () => { actorId.value = remoteGameClient?.userId || '' }
  const hasPersistedSession = () => readPersistedPeerSession() !== null
  const activeBridge = (): PeerHostGameBridge | null => activeHostBridge

  async function rebindIdentity(): Promise<boolean> {
    if (!remoteGameClient) return false
    const rebound = await remoteGameClient.rebindIdentity()
    actorId.value = rebound ? remoteGameClient.userId : ''
    return rebound
  }

  return {
    state, stateDetail, mode, roomCode, peerStates, peerDetails, gameKey, gameTitle,
    isHost, actorId, assignedActorId, connected, negotiatedCapabilities, hublessInvites, manualSeats,
    activeRelays, lastRelays, relaySelectionMode, relayStatuses, connectedRelayCount, diagnostic,
    pendingHostRestore, restoringHost, errorGameKey,
    getHublessHostNetwork, cancelHublessHostPreparation, refreshRelayStatuses,
    updateState, startMulti, startHublessHost, joinHublessGuest,
    createManualHostOffer, acceptManualGuestOffer, acceptManualHostAnswer,
    revokePeer, stop, reset, restore, restoreHostOnStartup, retryHostRestore,
    peekPersistedSession, rebindIdentity, syncClientActor,
    hasPersistedSession, activeBridge,
  }
})

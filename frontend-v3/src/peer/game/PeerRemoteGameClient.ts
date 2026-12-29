import {
  ALL_PEER_CAPABILITIES,
  PLAYER_OPERATION_BY_NAME,
  type PeerCapabilityGroup,
  type PeerGameOperation,
} from '@/peer/game/operationRegistry'
import type { PeerGameEventPayload } from '@/peer/game/protocol'
import type { MultiPeerConnectionSession } from '@/peer/session/MultiPeerConnectionSession'

interface PeerApiResult<T> {
  handled: boolean
  value?: T
}

export class PeerRemoteGameClient {
  private listeners = new Set<() => void>()
  private eventListeners = new Set<(event: PeerGameEventPayload) => void>()
  private actorId = ''
  private negotiatedCapabilities = new Set<PeerCapabilityGroup>(ALL_PEER_CAPABILITIES)
  private remoteProtocolVersion = 1

  constructor(
    private readonly session: MultiPeerConnectionSession,
    private readonly hostPeerId: string,
    readonly gameKey: string,
    readonly assignedActorId = '',
  ) {
    // 指定角色的邀请码优先于本机旧缓存；普通邀请码刷新时恢复此前创建的角色。
    this.actorId = assignedActorId || readStoredPeerActor(gameKey)
  }

  get userId(): string {
    return this.actorId
  }

  get protocolVersion(): number {
    return this.remoteProtocolVersion
  }

  setNegotiatedCapabilities(capabilities: readonly PeerCapabilityGroup[], protocolVersion: number): void {
    this.negotiatedCapabilities = new Set(capabilities)
    this.remoteProtocolVersion = protocolVersion
  }

  hasCapability(capability: PeerCapabilityGroup): boolean {
    return this.negotiatedCapabilities.has(capability)
  }

  subscribe(listener: () => void): () => void {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  subscribeEvents(listener: (event: PeerGameEventPayload) => void): () => void {
    this.eventListeners.add(listener)
    return () => this.eventListeners.delete(listener)
  }

  notifyStateChanged(event?: PeerGameEventPayload): void {
    const resolved: PeerGameEventPayload = event ?? { event: 'state.changed' }
    for (const listener of this.eventListeners) listener(resolved)
    for (const listener of this.listeners) listener()
  }

  handlesGamePath(path: string): boolean {
    return this.parseGamePath(path) !== null
  }

  async tryApi<T>(path: string, init: RequestInit = {}): Promise<PeerApiResult<T>> {
    const parsed = this.parseGamePath(path)
    if (!parsed) return { handled: false }
    const method = String(init.method || 'GET').toUpperCase()
    const body = parseRequestBody(init.body)

    if (method === 'POST' && parsed.tail === '/sse-ticket') {
      return { handled: true, value: { ticket: 'peer-data-channel' } as T }
    }

    const matched = matchPlayerRoute(method, parsed.tail, parsed.query, body)
    if (!matched) {
      throw new Error('peer_game_operation_not_supported')
    }

    const spec = PLAYER_OPERATION_BY_NAME[matched.operation]
    if (
      spec?.mutating
      && this.remoteProtocolVersion >= 2
      && !this.negotiatedCapabilities.has(spec.capability)
    ) {
      throw new Error('peer_capability_unsupported')
    }

    const priority = spec?.priority ?? 'high'
    const value = await this.session.requestGame(
      this.hostPeerId,
      matched.operation,
      matched.payload,
      priority,
    )
    if (matched.operation === 'player.create' && typeof value.user_id === 'string') {
      this.actorId = value.user_id
      writeStoredPeerActor(this.gameKey, this.actorId)
    }
    return { handled: true, value: value as T }
  }

  /** Fetch an allowlisted game image asset over P2P at low priority (never blocks gameplay). */
  async tryAssetBlob(path: string): Promise<Blob | null> {
    const parsed = this.parseGamePath(path)
    if (!parsed) return null
    const assetMatch = /^\/(avatars|scene-image|map-background-asset|generated-images)(?:\/([^/]+))?$/u.exec(parsed.tail)
    if (!assetMatch) return null
    const kind = assetMatch[1]
    const assetId = assetMatch[2] ? decodeURIComponent(assetMatch[2]) : ''
    if (kind !== 'scene-image' && !assetId) return null
    const response = await this.session.requestGame(
      this.hostPeerId,
      'asset.read',
      { kind, ...(assetId ? { asset_id: assetId } : {}) },
      'low',
    )
    const base64 = typeof response.base64 === 'string' ? response.base64 : ''
    const contentType = typeof response.content_type === 'string' ? response.content_type : 'application/octet-stream'
    if (!base64) return null
    const binary = atob(base64)
    const bytes = new Uint8Array(binary.length)
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i)
    return new Blob([bytes], { type: contentType })
  }

  /** 刷新/重连后向 host 恢复身份；失败（角色已删）则清除存档返回 false。 */
  async rebindIdentity(): Promise<boolean> {
    if (!this.actorId) return false
    try {
      const value = await this.session.requestGame(
        this.hostPeerId,
        'player.rebind',
        { user_id: this.actorId },
      )
      if (typeof value.user_id === 'string') {
        this.actorId = value.user_id
        writeStoredPeerActor(this.gameKey, this.actorId)
        return true
      }
      this.clearUnassignedActor()
      return false
    } catch {
      this.clearUnassignedActor()
      return false
    }
  }

  private clearUnassignedActor(): void {
    if (!this.assignedActorId) {
      this.actorId = ''
      clearStoredPeerActor(this.gameKey)
    }
  }

  private parseGamePath(path: string): { tail: string; query: URLSearchParams } | null {
    const [pathname, rawQuery = ''] = path.split('?', 2)
    const prefix = `/games/${encodeURIComponent(this.gameKey)}`
    if (pathname !== prefix && !pathname.startsWith(`${prefix}/`)) return null
    return { tail: pathname.slice(prefix.length), query: new URLSearchParams(rawQuery) }
  }
}

export function matchPlayerRoute(
  method: string,
  tail: string,
  query: URLSearchParams,
  body: Record<string, unknown>,
): { operation: PeerGameOperation; payload: Record<string, unknown> } | null {
  if (method === 'GET' && tail === '') return { operation: 'game.detail', payload: body }
  if (method === 'GET' && tail === '/characters') return { operation: 'game.characters', payload: body }
  if (method === 'GET' && tail === '/character-cards') return { operation: 'game.character_cards', payload: body }
  if (method === 'GET' && tail === '/log') return { operation: 'game.log', payload: Object.fromEntries(query) }
  if (method === 'GET' && tail === '/private-log') return { operation: 'game.private_log', payload: body }
  if (method === 'GET' && tail === '/investigation') return { operation: 'investigation.read', payload: body }
  if (method === 'POST' && tail === '/investigation/notes') return { operation: 'investigation.notes', payload: body }
  if (method === 'POST' && tail === '/investigation/hypotheses') return { operation: 'investigation.hypotheses', payload: body }
  if (method === 'POST' && tail === '/investigation/share/preview') return { operation: 'investigation.preview', payload: body }
  if (method === 'POST' && tail === '/investigation/share') return { operation: 'investigation.share', payload: body }
  if (method === 'GET' && tail === '/perception') return { operation: 'perception.read', payload: body }
  if (method === 'POST' && tail === '/perception/readable-mode') return { operation: 'perception.mode', payload: body }
  if (method === 'GET' && /^\/coc7\/carryover\/[^/]+$/u.test(tail)) return { operation: 'coc7.carryover', payload: {} }
  if (method === 'GET' && tail === '/coc7/status') return { operation: 'coc7.status', payload: body }
  if (method === 'POST' && tail === '/coc7/combined-roll') return { operation: 'coc7.combined', payload: body }
  if (method === 'POST' && tail === '/coc7/contacts') return { operation: 'coc7.contacts', payload: body }
  if (method === 'POST' && tail === '/coc7/encounter') return { operation: 'coc7.encounter', payload: body }
  if (method === 'GET' && tail === '/party-splits') return { operation: 'party.read', payload: body }
  if (method === 'POST' && tail === '/party-splits/messages') return { operation: 'party.send', payload: body }
  if (method === 'GET' && tail === '/epilogue') return { operation: 'game.epilogue', payload: body }
  const puzzleAttempt = /^\/puzzles\/([^/]+)\/attempt$/u.exec(tail)
  if (method === 'POST' && puzzleAttempt?.[1]) {
    return { operation: 'puzzle.attempt', payload: { answer: body.answer, puzzle_id: decodeURIComponent(puzzleAttempt[1]) } }
  }
  if (method === 'GET' && tail === '/puzzles') return { operation: 'puzzle.read', payload: body }
  if (method === 'GET' && tail === '/table-talk') return { operation: 'game.table_talk', payload: body }
  if (method === 'GET' && tail === '/speech') {
    const since = query.get('since')
    return { operation: 'game.speech.read', payload: since ? { since } : {} }
  }
  if (method === 'POST' && tail === '/say') return { operation: 'game.speech.send', payload: body }
  if (method === 'GET' && tail === '/map') return { operation: 'game.map', payload: body }
  if (method === 'GET' && tail === '/multiplayer') return { operation: 'game.multiplayer', payload: body }
  if (method === 'GET' && tail === '/player-context') return { operation: 'game.player_context', payload: body }
  if (method === 'GET' && tail === '/adventure') return { operation: 'game.adventure', payload: body }
  if (method === 'GET' && tail === '/run-story') return { operation: 'game.run_story', payload: body }
  if (method === 'GET' && tail === '/gameplay-view') return { operation: 'game.gameplay_view', payload: body }
  if (method === 'GET' && tail === '/generated-images') return { operation: 'game.generated_images', payload: body }
  if (method === 'GET' && tail === '/generated-images/storyboard') return { operation: 'game.storyboard', payload: body }
  if (method === 'GET' && tail === '/profile') return { operation: 'game.profile.read', payload: body }
  if (method === 'POST' && tail === '/profile/actions') return { operation: 'game.profile.action', payload: body }
  if (method === 'GET' && tail === '/sheet-proposals') return { operation: 'game.sheet_proposals', payload: body }
  if (method === 'GET' && tail === '/travel/options') return { operation: 'game.travel.options', payload: body }
  if (method === 'POST' && tail === '/travel/request') return { operation: 'game.travel.request', payload: body }
  if (method === 'GET' && tail === '/roll-requests') return { operation: 'roll.requests', payload: body }
  if (method === 'POST' && tail === '/roll-requests/quick') return { operation: 'roll.quick', payload: body }
  if (method === 'GET' && tail === '/check-modes') return { operation: 'check_modes.read', payload: body }
  if (method === 'GET' && tail === '/recovery') return { operation: 'recovery.read', payload: body }
  if (method === 'POST' && tail === '/recovery/request') return { operation: 'recovery.request', payload: body }
  if (method === 'POST' && tail === '/recovery/claim') return { operation: 'recovery.claim', payload: body }
  if (method === 'POST' && tail === '/players') return { operation: 'player.create', payload: body }
  if (method === 'POST' && tail === '/action') return { operation: 'action.submit', payload: body }
  if (method === 'POST' && tail === '/kp-question') return { operation: 'kp.question', payload: body }
  if (method === 'POST' && tail === '/kp-negotiate') return { operation: 'kp.negotiate', payload: body }
  if (method === 'POST' && tail === '/kp-negotiate/adopt') return { operation: 'kp.negotiate_adopt', payload: body }
  if (method === 'GET' && tail === '/views') {
    return {
      operation: 'ruleset.views',
      payload: { surface: query.get('surface'), language: query.get('language') },
    }
  }
  if (method === 'GET' && tail === '/available-actions') return { operation: 'ruleset.actions', payload: body }
  if (method === 'POST' && tail === '/intents') return { operation: 'ruleset.intent', payload: body }
  if (method === 'POST' && tail === '/combat/action') return { operation: 'combat.action', payload: body }
  if (method === 'GET' && tail === '/tactical-scenes') return { operation: 'tactical.scenes', payload: body }
  if (method === 'GET' && tail === '/tactical-scene') return { operation: 'tactical.scene', payload: body }

  const gameplayAction = /^\/gameplay-actions\/([^/]+)$/u.exec(tail)
  if (method === 'POST' && gameplayAction) {
    return {
      operation: 'game.gameplay_action',
      payload: { ...body, action_name: decodeURIComponent(gameplayAction[1]) },
    }
  }
  const gameplaySlot = /^\/gameplay-slots\/([^/]+)$/u.exec(tail)
  if (method === 'GET' && gameplaySlot) {
    return { operation: 'game.gameplay_slot', payload: { slot: decodeURIComponent(gameplaySlot[1]) } }
  }
  const pluginRulebooks = /^\/plugins\/([^/]+)\/rulebooks$/u.exec(tail)
  if (method === 'GET' && pluginRulebooks) {
    return { operation: 'game.plugin_rulebooks', payload: { plugin_id: decodeURIComponent(pluginRulebooks[1]) } }
  }
  const pluginRulebook = /^\/plugins\/([^/]+)\/rulebooks\/([^/]+)$/u.exec(tail)
  if (method === 'GET' && pluginRulebook) {
    return {
      operation: 'game.plugin_rulebook',
      payload: { plugin_id: decodeURIComponent(pluginRulebook[1]), entry_id: decodeURIComponent(pluginRulebook[2]) },
    }
  }
  const tacticalDetail = /^\/tactical-scenes\/([^/]+)$/u.exec(tail)
  if (method === 'GET' && tacticalDetail) {
    return {
      operation: 'tactical.scene.detail',
      payload: { scene_id: decodeURIComponent(tacticalDetail[1]) },
    }
  }
  const tacticalToken = /^\/tactical-scenes\/([^/]+)\/placeables\/tokens\/([^/]+)$/u.exec(tail)
  if (method === 'PATCH' && tacticalToken) {
    return {
      operation: 'tactical.token.move',
      payload: {
        ...body,
        scene_id: decodeURIComponent(tacticalToken[1]),
        token_id: decodeURIComponent(tacticalToken[2]),
      },
    }
  }
  const checkMode = /^\/check-modes\/seats\/([^/]+)\/request$/u.exec(tail)
  if (method === 'POST' && checkMode) return { operation: 'check_modes.request', payload: body }
  const push = /^\/checks\/([^/]+)\/push\/(request|confirm|decline)$/u.exec(tail)
  if (method === 'POST' && push) {
    return {
      operation: 'push.resolve',
      payload: { ...body, check_id: decodeURIComponent(push[1]), operation: push[2] },
    }
  }
  const luck = /^\/checks\/([^/]+)\/luck$/u.exec(tail)
  if (method === 'POST' && luck) {
    return { operation: 'luck.resolve', payload: { ...body, check_id: decodeURIComponent(luck[1]) } }
  }
  const reveal = /^\/checks\/([^/]+)\/reveal$/u.exec(tail)
  if (method === 'POST' && reveal) {
    return { operation: 'check.reveal', payload: { check_id: decodeURIComponent(reveal[1]) } }
  }
  if (method === 'POST' && tail === '/payments') return { operation: 'payment.create', payload: body }
  const payment = /^\/payments\/([^/]+)$/u.exec(tail)
  if (method === 'POST' && payment) {
    return { operation: 'payment.resolve', payload: { ...body, payment_id: decodeURIComponent(payment[1]) } }
  }
  const away = /^\/players\/([^/]+)\/away$/u.exec(tail)
  if (method === 'POST' && away) return { operation: 'player.away', payload: body }
  const character = /^\/character\/([^/]+)$/u.exec(tail)
  if (method === 'PUT' && character) return { operation: 'character.update', payload: body }
  const decision = /^\/decisions\/([^/]+)$/u.exec(tail)
  if (method === 'POST' && decision) {
    return { operation: 'ruleset.decision', payload: { ...body, decision_id: decodeURIComponent(decision[1]) } }
  }
  const profile = /^\/character\/([^/]+)\/profile$/u.exec(tail)
  if (method === 'PATCH' && profile) return { operation: 'character.profile', payload: body }
  const sheetProposal = /^\/character\/([^/]+)\/sheet-proposals$/u.exec(tail)
  if (method === 'POST' && sheetProposal) return { operation: 'character.sheet_proposal', payload: body }
  const spells = /^\/character\/([^/]+)\/spells$/u.exec(tail)
  if (method === 'GET' && spells) return { operation: 'character.spells', payload: body }
  const restOptions = /^\/character\/([^/]+)\/rest\/options$/u.exec(tail)
  if (method === 'GET' && restOptions) return { operation: 'character.rest.options', payload: body }
  const rest = /^\/character\/([^/]+)\/rest$/u.exec(tail)
  if (method === 'POST' && rest) return { operation: 'character.rest', payload: body }
  const ritualOptions = /^\/character\/([^/]+)\/ritual\/options$/u.exec(tail)
  if (method === 'GET' && ritualOptions) return { operation: 'character.ritual.options', payload: body }
  const ritual = /^\/character\/([^/]+)\/ritual$/u.exec(tail)
  if (method === 'POST' && ritual) return { operation: 'character.ritual', payload: body }
  const advancement = /^\/character\/([^/]+)\/advancement\/(preview|apply)$/u.exec(tail)
  if (method === 'POST' && advancement?.[2] === 'preview') {
    return { operation: 'character.advancement.preview', payload: body }
  }
  if (method === 'POST' && advancement?.[2] === 'apply') {
    return { operation: 'character.advancement.apply', payload: body }
  }
  const roll = /^\/roll-requests\/([^/]+)\/roll$/u.exec(tail)
  if (method === 'POST' && roll) {
    return { operation: 'roll.resolve', payload: { ...body, request_id: decodeURIComponent(roll[1]) } }
  }
  return null
}

let activeRemoteClient: PeerRemoteGameClient | null = null

export function setActivePeerGameClient(client: PeerRemoteGameClient | null): void {
  activeRemoteClient = client
}

export function activePeerGameClient(): PeerRemoteGameClient | null {
  return activeRemoteClient
}

function parseRequestBody(body: BodyInit | null | undefined): Record<string, unknown> {
  if (body === undefined || body === null || body === '') return {}
  if (typeof body !== 'string') throw new Error('peer_game_json_body_required')
  let parsed: unknown
  try {
    parsed = JSON.parse(body)
  } catch {
    throw new Error('peer_game_json_body_required')
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('peer_game_json_body_required')
  }
  return parsed as Record<string, unknown>
}

const PEER_ACTOR_KEY_PREFIX = 'diceframe_peer_actor_'

function readStoredPeerActor(gameKey: string): string {
  try {
    return localStorage.getItem(PEER_ACTOR_KEY_PREFIX + gameKey) || ''
  } catch {
    return ''
  }
}

function writeStoredPeerActor(gameKey: string, actorId: string): void {
  try {
    localStorage.setItem(PEER_ACTOR_KEY_PREFIX + gameKey, actorId)
  } catch {
    // 存储不可用时身份只在内存，刷新后降级为重建角色。
  }
}

function clearStoredPeerActor(gameKey: string): void {
  try {
    localStorage.removeItem(PEER_ACTOR_KEY_PREFIX + gameKey)
  } catch {
    // ignore storage removal errors
  }
}

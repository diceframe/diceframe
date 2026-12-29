import {
  ALLOWED_PEER_ASSET_KINDS,
  MAX_PEER_ASSET_BYTES,
  type PeerGameOperation,
} from '@/peer/game/operationRegistry'
import {
  COC7_PLAYER_ENCOUNTER_ACTIONS,
  JOIN_CHARACTER_FIELDS,
  MUTATING_OPERATIONS,
  lobbyDetail,
  sanitizePayload,
} from '@/peer/game/bridgePolicy'

export type PeerLocalApiExecutor = (
  path: string,
  init?: RequestInit,
) => Promise<unknown>

export type PeerLocalBinaryExecutor = (
  path: string,
) => Promise<{ blob: Blob; contentType: string }>

const MAX_REQUESTS_PER_MINUTE = 180
const MAX_IN_FLIGHT_PER_PEER = 8
const ALLOWED_ASSET_MIME_PREFIXES = ['image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/avif']

export class PeerHostGameBridge {
  private readonly actorByPeer = new Map<string, string>()
  private readonly assignedActorByPeer: Map<string, string>
  private readonly revokedPeers = new Set<string>()
  private readonly requestTimes = new Map<string, number[]>()
  private readonly inFlight = new Map<string, number>()
  private readonly waiters = new Map<string, Array<() => void>>()

  constructor(
    readonly gameKey: string,
    private readonly executor: PeerLocalApiExecutor,
    private readonly onMutation: () => void,
    assignedActorByPeer: Readonly<Record<string, string>> = {},
    boundActorByPeer: Readonly<Record<string, string>> = {},
    private readonly onActorBinding: (peerId: string, actorId: string) => void = () => undefined,
    private readonly binaryExecutor?: PeerLocalBinaryExecutor,
  ) {
    if (!gameKey || gameKey.length > 512) throw new Error('invalid_game_key')
    this.assignedActorByPeer = new Map(
      Object.entries(assignedActorByPeer).filter(([, actorId]) => Boolean(actorId)),
    )
    for (const [peerId, actorId] of Object.entries(boundActorByPeer)) {
      if (actorId) this.actorByPeer.set(peerId, actorId)
    }
  }

  boundActorId(peerId: string): string {
    return this.actorByPeer.get(peerId) || ''
  }

  assignPeerActor(peerId: string, actorId: string): void {
    if (!peerId || !actorId || this.revokedPeers.has(peerId)) return
    this.assignedActorByPeer.set(peerId, actorId)
  }

  revokePeer(peerId: string): void {
    this.revokedPeers.add(peerId)
    this.actorByPeer.delete(peerId)
    this.assignedActorByPeer.delete(peerId)
    this.requestTimes.delete(peerId)
    this.inFlight.delete(peerId)
    this.waiters.delete(peerId)
  }

  async handle(
    peerId: string,
    operation: PeerGameOperation,
    payload: Record<string, unknown>,
  ): Promise<Record<string, unknown>> {
    if (this.revokedPeers.has(peerId)) throw new Error('seat_revoked')
    await this.admit(peerId)
    try {
      const sanitized = sanitizePayload(operation, payload)
      const result = await this.dispatch(peerId, operation, sanitized)
      const recoveryChanged = !operation.startsWith('recovery.') || (result.ok === true && !result.duplicate)
      if (recoveryChanged && (
        MUTATING_OPERATIONS.has(operation)
        || (operation === 'kp.question' && sanitized.visibility === 'party')
      )) this.onMutation()
      return result
    } finally {
      this.release(peerId)
    }
  }

  /** 每分钟总量限流直接拒绝；并发超限排队等空位（游玩页挂载会并发十几个读请求，不能抛错）。 */
  private admit(peerId: string): Promise<void> {
    const now = Date.now()
    const recent = (this.requestTimes.get(peerId) ?? [])
      .filter(timestamp => now - timestamp < 60_000)
    if (recent.length >= MAX_REQUESTS_PER_MINUTE) {
      return Promise.reject(new Error('peer_game_rate_limited'))
    }
    recent.push(now)
    this.requestTimes.set(peerId, recent)
    const active = this.inFlight.get(peerId) ?? 0
    if (active < MAX_IN_FLIGHT_PER_PEER) {
      this.inFlight.set(peerId, active + 1)
      return Promise.resolve()
    }
    return new Promise(resolve => {
      const list = this.waiters.get(peerId) ?? []
      list.push(resolve)
      this.waiters.set(peerId, list)
    })
  }

  /** 释放一个并发位：优先 handed off 给排队者（计数不变），否则递减。 */
  private release(peerId: string): void {
    const next = (this.waiters.get(peerId) ?? []).shift()
    if (next) {
      next()
      return
    }
    this.inFlight.set(peerId, Math.max(0, (this.inFlight.get(peerId) ?? 1) - 1))
  }

  private async dispatch(
    peerId: string,
    operation: PeerGameOperation,
    payload: Record<string, unknown>,
  ): Promise<Record<string, unknown>> {
    const game = encodeURIComponent(this.gameKey)
    const current = await this.execute(`/games/${game}`)
    if (!current.game_key) throw new Error('game_not_found')
    if (current.player_access_open === false) throw new Error('player_access_closed')
    if (operation === 'player.create') {
      if (this.assignedActorByPeer.has(peerId)) throw new Error('player_invite_has_identity')
      const existingActor = this.actorByPeer.get(peerId)
      if (existingActor) return { ok: true, user_id: existingActor, reused: true }
      const playerCount = Number(current.player_count || 0)
      const maxPlayers = Number(current.max_players || 6)
      if (playerCount >= maxPlayers) throw new Error('game_room_full')
      const character = { ...payload, user_id: undefined, join_as_new: true }
      const result = await this.execute(`/games/${game}/players`, {
        method: 'POST',
        body: JSON.stringify(character),
      })
      const actorId = typeof result.user_id === 'string' ? result.user_id : ''
      if (!actorId) throw new Error(String(result.error || 'player_creation_failed'))
      this.bindActor(peerId, actorId)
      // The seat's share credential stays on the host: a guest acts only
      // through this bridge, never with its own HTTP identity.
      const guestResult = { ...result }
      delete guestResult.seat_token
      return guestResult
    }
    if (operation === 'player.rebind') {
      // 邀请中指定的已有角色，或该 peer 此前创建并已持久化的角色，才允许恢复。
      // 不能让持有普通“新玩家”邀请码的客户端枚举并冒充任意已有角色。
      const claimedActor = requiredIdentifier(payload.user_id, 'user_id')
      const allowedActor = this.actorByPeer.get(peerId) || this.assignedActorByPeer.get(peerId) || ''
      if (!allowedActor || claimedActor !== allowedActor) {
        throw new Error('player_identity_not_assigned')
      }
      const claimedBy = [...this.actorByPeer.entries()]
        .find(([, actor]) => actor === claimedActor)
      if (claimedBy && claimedBy[0] !== peerId) throw new Error('player_identity_taken')
      const characters = await this.execute(
        `/games/${game}/characters?share=1&user=${encodeURIComponent(claimedActor)}`,
      )
      const players = Array.isArray(characters.players) ? characters.players : []
      const exists = players.some(player => (
        player && typeof player === 'object' && player.user_id === claimedActor
      ))
      if (!exists) throw new Error('player_identity_unknown')
      this.bindActor(peerId, claimedActor)
      return { ok: true, user_id: claimedActor, rebound: true }
    }

    const actorId = this.actorByPeer.get(peerId) || ''
    const actorQuery = actorId
      ? `user=${encodeURIComponent(actorId)}&share=1&delegate=1`
      : 'share=1'
    const read = (suffix: string) => this.execute(
      `/games/${game}${suffix}${suffix.includes('?') ? '&' : '?'}${actorQuery}`,
    )
    const write = (suffix: string, body: Record<string, unknown>, method: 'POST' | 'PUT' | 'PATCH' = 'POST') => (
      this.execute(
        `/games/${game}${suffix}${suffix.includes('?') ? '&' : '?'}${actorQuery}`,
        { method, body: JSON.stringify(body) },
      )
    )

    if (operation === 'game.detail') {
      const detail = actorId ? await read('') : lobbyDetail(current)
      return { ...detail, has_room_password: false, peer_transport: true }
    }
    if (operation === 'game.player_context') {
      return { ok: true, preview: false, delegate: false, user_id: actorId }
    }
    if (operation === 'game.character_cards') {
      // Backend restricts `?share=1` strictly to shareable/plugin cards (never host private cards).
      return read('/character-cards')
    }
    if (!actorId) {
      // JoinView needs the public ruleset bootstrap before binding, never the host roster.
      if (operation === 'game.characters') {
        const source = await read('/characters')
        const result: Record<string, unknown> = { players: [], npcs: [] }
        for (const field of JOIN_CHARACTER_FIELDS) {
          if (field in source) result[field] = source[field]
        }
        return result
      }
      throw new Error('player_identity_required')
    }
    if (operation === 'game.characters') return read('/characters')
    if (operation === 'roll.requests') return read('/roll-requests')
    if (operation === 'roll.quick') return write('/roll-requests/quick', payload)
    if (operation === 'check_modes.read') return read('/check-modes')
    if (operation === 'recovery.read') return read('/recovery')
    if (operation === 'recovery.request') return write('/recovery/request', payload)
    if (operation === 'recovery.claim') return write('/recovery/claim', payload)
    if (operation === 'check_modes.request') {
      return write(`/check-modes/seats/${encodeURIComponent(actorId)}/request`, payload)
    }
    if (operation === 'game.log') {
      const page = boundedInteger(payload.page, 1, 10_000, 1)
      const perPage = boundedInteger(payload.per_page, 1, 100, 50)
      return read(`/log?page=${page}&per_page=${perPage}`)
    }
    if (operation === 'game.private_log') return read('/private-log')
    if (operation === 'investigation.read') return read('/investigation')
    if (operation === 'investigation.notes') return write('/investigation/notes', payload)
    if (operation === 'investigation.hypotheses') return write('/investigation/hypotheses', payload)
    if (operation === 'investigation.preview') return write('/investigation/share/preview', payload)
    if (operation === 'investigation.share') return write('/investigation/share', payload)
    if (operation === 'perception.read') return read('/perception')
    if (operation === 'perception.mode') return write('/perception/readable-mode', payload)
    if (operation === 'coc7.carryover') return read(`/coc7/carryover/${encodeURIComponent(actorId)}`)
    if (operation === 'coc7.status') return read('/coc7/status')
    if (operation === 'coc7.combined') return write('/coc7/combined-roll', payload)
    if (operation === 'coc7.contacts') return write('/coc7/contacts', payload)
    if (operation === 'coc7.encounter') {
      const action = requiredIdentifier(payload.action, 'action').trim().toLowerCase()
      if (!COC7_PLAYER_ENCOUNTER_ACTIONS.has(action)) {
        throw new Error('coc7_encounter_action_forbidden')
      }
      const actionPayload = payload.payload && typeof payload.payload === 'object' && !Array.isArray(payload.payload)
        ? payload.payload
        : {}
      return write('/coc7/encounter', { action, payload: actionPayload })
    }
    if (operation === 'party.read') return read('/party-splits')
    if (operation === 'party.send') return write('/party-splits/messages', payload)
    if (operation === 'game.epilogue') return read('/epilogue')
    if (operation === 'puzzle.attempt') {
      const id = requiredIdentifier(payload.puzzle_id, 'puzzle_id')
      if (id === '.' || id === '..' || /[/\\]/u.test(id)) throw new Error('invalid_puzzle_id')
      return write(`/puzzles/${encodeURIComponent(id)}/attempt`, { answer: payload.answer })
    }
    if (operation === 'puzzle.read') return read('/puzzles')
    if (operation === 'game.table_talk') return read('/table-talk')
    if (operation === 'game.speech.read') {
      const since = typeof payload.since === 'string' && payload.since.length <= 128
        ? `?since=${encodeURIComponent(payload.since)}`
        : ''
      return read(`/speech${since}`)
    }
    if (operation === 'game.speech.send') {
      return write('/say', {
        text: typeof payload.text === 'string' ? payload.text : '',
        mode: typeof payload.mode === 'string' ? payload.mode : 'in_character',
        audience: typeof payload.audience === 'string' ? payload.audience : 'table',
      })
    }
    if (operation === 'game.map') return read('/map')
    if (operation === 'game.multiplayer') return read('/multiplayer')
    if (operation === 'game.adventure') return read('/adventure')
    if (operation === 'game.run_story') return read('/run-story')
    if (operation === 'game.gameplay_view') return read('/gameplay-view')
    if (operation === 'game.gameplay_action') {
      const actionName = requiredIdentifier(payload.action_name, 'action_name')
      const { action_name: _ignored, ...rest } = payload
      return write(`/gameplay-actions/${encodeURIComponent(actionName)}`, rest)
    }
    if (operation === 'game.gameplay_slot') {
      const slot = requiredIdentifier(payload.slot, 'slot')
      return read(`/gameplay-slots/${encodeURIComponent(slot)}`)
    }
    if (operation === 'game.generated_images') return read('/generated-images')
    if (operation === 'game.storyboard') return read('/generated-images/storyboard')
    if (operation === 'game.plugin_rulebooks') {
      const pluginId = requiredIdentifier(payload.plugin_id, 'plugin_id')
      return read(`/plugins/${encodeURIComponent(pluginId)}/rulebooks`)
    }
    if (operation === 'game.plugin_rulebook') {
      const pluginId = requiredIdentifier(payload.plugin_id, 'plugin_id')
      const entryId = requiredIdentifier(payload.entry_id, 'entry_id')
      return read(`/plugins/${encodeURIComponent(pluginId)}/rulebooks/${encodeURIComponent(entryId)}`)
    }
    if (operation === 'game.profile.read') return read('/profile')
    if (operation === 'game.profile.action') return write('/profile/actions', payload)
    if (operation === 'game.sheet_proposals') return read('/sheet-proposals')
    if (operation === 'game.travel.options') return read('/travel/options')
    if (operation === 'game.travel.request') return write('/travel/request', payload)
    if (operation === 'tactical.scenes') return read('/tactical-scenes')
    if (operation === 'tactical.scene') return read('/tactical-scene')
    if (operation === 'tactical.scene.detail') {
      const sceneId = requiredIdentifier(payload.scene_id, 'scene_id')
      return read(`/tactical-scenes/${encodeURIComponent(sceneId)}`)
    }
    if (operation === 'tactical.token.move') {
      const sceneId = requiredIdentifier(payload.scene_id, 'scene_id')
      const tokenId = requiredIdentifier(payload.token_id, 'token_id')
      const { scene_id: _s, token_id: _t, ...body } = payload
      return write(
        `/tactical-scenes/${encodeURIComponent(sceneId)}/placeables/tokens/${encodeURIComponent(tokenId)}`,
        body,
        'PATCH',
      )
    }
    if (operation === 'combat.action') return write('/combat/action', payload)
    if (operation === 'player.away') {
      return write(`/players/${encodeURIComponent(actorId)}/away`, {
        away: Boolean(payload.away),
      })
    }
    if (operation === 'action.submit') return write('/action', payload)
    if (operation === 'kp.question') return write('/kp-question', payload)
    if (operation === 'kp.negotiate') return write('/kp-negotiate', payload)
    if (operation === 'kp.negotiate_adopt') return write('/kp-negotiate/adopt', payload)
    if (operation === 'ruleset.views') {
      const query = new URLSearchParams()
      for (const key of ['surface', 'language']) {
        const value = payload[key]
        if (typeof value === 'string' && value.length > 0 && value.length <= 64) query.set(key, value)
      }
      return read(query.size ? `/views?${query}` : '/views')
    }
    if (operation === 'ruleset.actions') return read('/available-actions')
    if (operation === 'ruleset.intent') return write('/intents', payload)
    if (operation === 'ruleset.decision') {
      const decisionId = requiredIdentifier(payload.decision_id, 'decision_id')
      return write(`/decisions/${encodeURIComponent(decisionId)}`, payload)
    }
    if (operation === 'luck.resolve') {
      const checkId = requiredIdentifier(payload.check_id, 'check_id')
      return write(`/checks/${encodeURIComponent(checkId)}/luck`, {
        spend: Boolean(payload.spend),
      })
    }
    if (operation === 'check.reveal') {
      const checkId = requiredIdentifier(payload.check_id, 'check_id')
      return write(`/checks/${encodeURIComponent(checkId)}/reveal`, {})
    }
    if (operation === 'push.resolve') {
      const checkId = requiredIdentifier(payload.check_id, 'check_id')
      const choice = requiredIdentifier(payload.operation, 'operation')
      if (!['request', 'confirm', 'decline'].includes(choice)) throw new Error('Keeper decisions require the host')
      const { check_id: _checkId, operation: _operation, ...choiceBody } = payload
      return write(`/checks/${encodeURIComponent(checkId)}/push/${choice}`, choiceBody)
    }
    if (operation === 'payment.create') {
      return write('/payments', {
        payer_uid: actorId,
        recipient_uid: actorId,
        source: 'player_self',
        amount: Number(payload.amount) || 0,
        reason: typeof payload.reason === 'string' ? payload.reason : '',
        items: Array.isArray(payload.items) ? payload.items : [],
      })
    }
    if (operation === 'payment.resolve') {
      const paymentId = requiredIdentifier(payload.payment_id, 'payment_id')
      return write(`/payments/${encodeURIComponent(paymentId)}`, {
        accepted: Boolean(payload.accepted),
      })
    }
    if (operation === 'character.update') {
      return write(`/character/${encodeURIComponent(actorId)}`, payload, 'PUT')
    }
    if (operation === 'character.profile') {
      return write(`/character/${encodeURIComponent(actorId)}/profile`, payload, 'PATCH')
    }
    if (operation === 'character.sheet_proposal') {
      return write(`/character/${encodeURIComponent(actorId)}/sheet-proposals`, payload)
    }
    if (operation === 'character.rest') {
      return write(`/character/${encodeURIComponent(actorId)}/rest`, payload)
    }
    if (operation === 'character.rest.options') {
      return read(`/character/${encodeURIComponent(actorId)}/rest/options`)
    }
    if (operation === 'character.ritual') {
      return write(`/character/${encodeURIComponent(actorId)}/ritual`, payload)
    }
    if (operation === 'character.ritual.options') {
      return read(`/character/${encodeURIComponent(actorId)}/ritual/options`)
    }
    if (operation === 'character.spells') {
      // 只读：actor 来自 peer 绑定，客户端不能借路径参数读别人的卡。
      return read(`/character/${encodeURIComponent(actorId)}/spells`)
    }
    if (operation === 'character.advancement.preview') {
      return write(`/character/${encodeURIComponent(actorId)}/advancement/preview`, payload)
    }
    if (operation === 'character.advancement.apply') {
      return write(`/character/${encodeURIComponent(actorId)}/advancement/apply`, payload)
    }
    if (operation === 'roll.resolve') {
      const requestId = requiredIdentifier(payload.request_id, 'request_id')
      return write(`/roll-requests/${encodeURIComponent(requestId)}/roll`, {
        run_id: payload.run_id,
        target_uid: actorId,
      })
    }
    if (operation === 'asset.read') {
      return this.readAsset(game, actorQuery, payload)
    }
    throw new Error('peer_game_operation_not_supported')
  }

  private async readAsset(
    encodedGame: string,
    actorQuery: string,
    payload: Record<string, unknown>,
  ): Promise<Record<string, unknown>> {
    if (!this.binaryExecutor) throw new Error('peer_asset_transfer_unavailable')
    const kind = requiredIdentifier(payload.kind, 'kind')
    if (!ALLOWED_PEER_ASSET_KINDS.has(kind)) throw new Error('peer_asset_kind_forbidden')
    const assetId = payload.asset_id !== undefined && payload.asset_id !== ''
      ? requiredAssetId(payload.asset_id)
      : ''
    const suffix = kind === 'scene-image'
      ? '/scene-image'
      : `/${kind}/${encodeURIComponent(requiredAssetId(assetId))}`
    const { blob, contentType } = await this.binaryExecutor(`/games/${encodedGame}${suffix}?${actorQuery}`)
    const mime = (contentType || blob.type || '').split(';', 1)[0].trim().toLowerCase()
    if (!ALLOWED_ASSET_MIME_PREFIXES.includes(mime)) throw new Error('peer_asset_mime_forbidden')
    if (blob.size > MAX_PEER_ASSET_BYTES) throw new Error('peer_asset_too_large')
    const bytes = new Uint8Array(await blob.arrayBuffer())
    let binary = ''
    for (let i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
    }
    return { ok: true, content_type: mime, base64: btoa(binary), byte_length: bytes.length }
  }

  private async execute(path: string, init?: RequestInit): Promise<Record<string, unknown>> {
    const value = await this.executor(path, init)
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new Error('invalid_local_game_response')
    }
    return value as Record<string, unknown>
  }

  private bindActor(peerId: string, actorId: string): void {
    this.actorByPeer.set(peerId, actorId)
    this.onActorBinding(peerId, actorId)
  }
}

function boundedInteger(
  value: unknown,
  minimum: number,
  maximum: number,
  fallback: number,
): number {
  const parsed = Number(value)
  return Number.isInteger(parsed) && parsed >= minimum && parsed <= maximum ? parsed : fallback
}

function requiredIdentifier(value: unknown, name: string): string {
  if (typeof value !== 'string' || !value || value.length > 128) {
    throw new Error(`invalid_${name}`)
  }
  return value
}

function requiredAssetId(value: unknown): string {
  if (
    typeof value !== 'string'
    || !value
    || value.length > 200
    || value.includes('..')
    || value.includes('/')
    || value.includes('\\')
  ) {
    throw new Error('invalid_asset_id')
  }
  return value
}

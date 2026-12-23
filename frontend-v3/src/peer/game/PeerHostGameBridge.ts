import type { PeerGameOperation } from '@/peer/game/protocol'
import {
  JOIN_CHARACTER_FIELDS,
  MUTATING_OPERATIONS,
  lobbyDetail,
  sanitizePayload,
} from '@/peer/game/bridgePolicy'

export type PeerLocalApiExecutor = (
  path: string,
  init?: RequestInit,
) => Promise<unknown>

const MAX_REQUESTS_PER_MINUTE = 120
const MAX_IN_FLIGHT_PER_PEER = 8

export class PeerHostGameBridge {
  private readonly actorByPeer = new Map<string, string>()
  private readonly assignedActorByPeer: Map<string, string>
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
  ) {
    if (!gameKey || gameKey.length > 512) throw new Error('invalid_game_key')
    this.assignedActorByPeer = new Map(
      Object.entries(assignedActorByPeer).filter(([, actorId]) => Boolean(actorId)),
    )
    for (const [peerId, actorId] of Object.entries(boundActorByPeer)) {
      if (actorId) this.actorByPeer.set(peerId, actorId)
    }
  }

  async handle(
    peerId: string,
    operation: PeerGameOperation,
    payload: Record<string, unknown>,
  ): Promise<Record<string, unknown>> {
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
    const write = (suffix: string, body: Record<string, unknown>) => (
      this.execute(
        `/games/${game}${suffix}${suffix.includes('?') ? '&' : '?'}${actorQuery}`,
        { method: 'POST', body: JSON.stringify(body) },
      )
    )

    if (operation === 'game.detail') {
      const detail = actorId ? await read('') : lobbyDetail(current)
      return { ...detail, has_room_password: false, peer_transport: true }
    }
    if (operation === 'game.player_context') {
      return { ok: true, preview: false, delegate: false, user_id: actorId }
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
    if (operation === 'check_modes.read') return read('/check-modes')
    if (operation === 'recovery.read') return read('/recovery')
    if (operation === 'recovery.request') return write('/recovery/request', payload)
    if (operation === 'recovery.claim') return write('/recovery/claim', payload)
    if (operation === 'check_modes.request') return write(`/check-modes/seats/${encodeURIComponent(actorId)}/request`, payload)
    if (operation === 'game.log') {
      const page = boundedInteger(payload.page, 1, 10_000, 1)
      const perPage = boundedInteger(payload.per_page, 1, 100, 50)
      return read(`/log?page=${page}&per_page=${perPage}`)
    }
    if (operation === 'game.private_log') return read('/private-log')
    if (operation === 'game.table_talk') return read('/table-talk')
    if (operation === 'game.map') return read('/map')
    if (operation === 'player.away') {
      return write(`/players/${encodeURIComponent(actorId)}/away`, {
        away: Boolean(payload.away),
      })
    }
    if (operation === 'action.submit') return write('/action', payload)
    if (operation === 'kp.question') return write('/kp-question', payload)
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
    if (operation === 'payment.resolve') {
      const paymentId = requiredIdentifier(payload.payment_id, 'payment_id')
      return write(`/payments/${encodeURIComponent(paymentId)}`, {
        accepted: Boolean(payload.accepted),
      })
    }
    if (operation === 'character.update') {
      return this.execute(
        `/games/${game}/character/${encodeURIComponent(actorId)}?${actorQuery}`,
        { method: 'PUT', body: JSON.stringify(payload) },
      )
    }
    if (operation === 'character.profile') {
      return this.execute(
        `/games/${game}/character/${encodeURIComponent(actorId)}/profile?${actorQuery}`,
        { method: 'PATCH', body: JSON.stringify(payload) },
      )
    }
    if (operation === 'character.rest') {
      return write(`/character/${encodeURIComponent(actorId)}/rest`, payload)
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
    throw new Error('peer_game_operation_not_supported')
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

import type { PeerGameOperation } from '@/peer/game/protocol'
import type { MultiPeerConnectionSession } from '@/peer/session/MultiPeerConnectionSession'

interface PeerApiResult<T> {
  handled: boolean
  value?: T
}

export class PeerRemoteGameClient {
  private listeners = new Set<() => void>()
  private actorId = ''

  constructor(
    private readonly session: MultiPeerConnectionSession,
    private readonly hostPeerId: string,
    readonly gameKey: string,
    assignedActorId = '',
  ) {
    // 指定角色的邀请码优先于本机旧缓存；普通邀请码刷新时恢复此前创建的角色。
    this.actorId = assignedActorId || readStoredPeerActor(gameKey)
  }

  get userId(): string {
    return this.actorId
  }

  subscribe(listener: () => void): () => void {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  notifyStateChanged(): void {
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
    let operation: PeerGameOperation
    let payload: Record<string, unknown> = body

    if (method === 'GET' && parsed.tail === '') operation = 'game.detail'
    else if (method === 'GET' && parsed.tail === '/characters') operation = 'game.characters'
    else if (method === 'GET' && parsed.tail === '/character-cards') {
      return { handled: true, value: { cards: [] } as T }
    } else if (method === 'GET' && parsed.tail === '/log') {
      operation = 'game.log'
      payload = Object.fromEntries(parsed.query)
    } else if (method === 'GET' && parsed.tail === '/private-log') operation = 'game.private_log'
    else if (method === 'GET' && parsed.tail === '/table-talk') operation = 'game.table_talk'
    else if (method === 'GET' && parsed.tail === '/map') operation = 'game.map'
    else if (method === 'GET' && parsed.tail === '/player-context') operation = 'game.player_context'
    else if (method === 'GET' && parsed.tail === '/roll-requests') operation = 'roll.requests'
    else if (method === 'GET' && parsed.tail === '/check-modes') operation = 'check_modes.read'
    else if (method === 'GET' && parsed.tail === '/recovery') operation = 'recovery.read'
    else if (method === 'POST' && parsed.tail === '/recovery/request') operation = 'recovery.request'
    else if (method === 'POST' && parsed.tail === '/recovery/claim') operation = 'recovery.claim'
    else if (method === 'POST' && parsed.tail === '/players') operation = 'player.create'
    else if (method === 'POST' && parsed.tail === '/action') operation = 'action.submit'
    else if (method === 'POST' && parsed.tail === '/kp-question') operation = 'kp.question'
    else if (method === 'GET' && parsed.tail === '/available-actions') operation = 'ruleset.actions'
    else if (method === 'POST' && parsed.tail === '/intents') operation = 'ruleset.intent'
    else {
      const luck = /^\/checks\/([^/]+)\/luck$/u.exec(parsed.tail)
      const reveal = /^\/checks\/([^/]+)\/reveal$/u.exec(parsed.tail)
      const push = /^\/checks\/([^/]+)\/push\/(request|confirm|decline)$/u.exec(parsed.tail)
      const payment = /^\/payments\/([^/]+)$/u.exec(parsed.tail)
      const away = /^\/players\/([^/]+)\/away$/u.exec(parsed.tail)
      const character = /^\/character\/([^/]+)$/u.exec(parsed.tail)
      const decision = /^\/decisions\/([^/]+)$/u.exec(parsed.tail)
      const profile = /^\/character\/([^/]+)\/profile$/u.exec(parsed.tail)
      const rest = /^\/character\/([^/]+)\/rest$/u.exec(parsed.tail)
      const spells = /^\/character\/([^/]+)\/spells$/u.exec(parsed.tail)
      const advancement = /^\/character\/([^/]+)\/advancement\/(preview|apply)$/u.exec(parsed.tail)
      const roll = /^\/roll-requests\/([^/]+)\/roll$/u.exec(parsed.tail)
      const checkMode = /^\/check-modes\/seats\/([^/]+)\/request$/u.exec(parsed.tail)
      if (method === 'POST' && checkMode) {
        operation = 'check_modes.request'
      } else if (method === 'POST' && push) {
        operation = 'push.resolve'
        payload = { ...body, check_id: decodeURIComponent(push[1]), operation: push[2] }
      } else if (method === 'POST' && luck) {
        operation = 'luck.resolve'
        payload = { ...body, check_id: decodeURIComponent(luck[1]) }
      } else if (method === 'POST' && reveal) {
        operation = 'check.reveal'
        payload = { check_id: decodeURIComponent(reveal[1]) }
      } else if (method === 'POST' && payment) {
        operation = 'payment.resolve'
        payload = { ...body, payment_id: decodeURIComponent(payment[1]) }
      } else if (method === 'POST' && away) {
        operation = 'player.away'
      } else if (method === 'PUT' && character) {
        operation = 'character.update'
      } else if (method === 'POST' && decision) {
        operation = 'ruleset.decision'
        payload = { ...body, decision_id: decodeURIComponent(decision[1]) }
      } else if (method === 'PATCH' && profile) {
        operation = 'character.profile'
      } else if (method === 'GET' && spells) {
        // 升级面板要读 policy 与候选法术；读的是自己那张卡，host 侧只用
        // 绑定身份，路径里的 uid 不参与授权判定。
        operation = 'character.spells'
      } else if (method === 'POST' && rest) {
        operation = 'character.rest'
      } else if (method === 'POST' && advancement?.[2] === 'preview') {
        operation = 'character.advancement.preview'
      } else if (method === 'POST' && advancement?.[2] === 'apply') {
        operation = 'character.advancement.apply'
      } else if (method === 'POST' && roll) {
        operation = 'roll.resolve'
        payload = { ...body, request_id: decodeURIComponent(roll[1]) }
      } else if (method === 'POST' && parsed.tail === '/sse-ticket') {
        return { handled: true, value: { ticket: 'peer-data-channel' } as T }
      } else {
        throw new Error('peer_game_operation_not_supported')
      }
    }

    const value = await this.session.requestGame(this.hostPeerId, operation, payload)
    if (operation === 'player.create' && typeof value.user_id === 'string') {
      this.actorId = value.user_id
      writeStoredPeerActor(this.gameKey, this.actorId)
    }
    return { handled: true, value: value as T }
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
      return false
    } catch {
      return false
    }
  }

  private parseGamePath(path: string): { tail: string; query: URLSearchParams } | null {
    const [pathname, rawQuery = ''] = path.split('?', 2)
    const prefix = `/games/${encodeURIComponent(this.gameKey)}`
    if (pathname !== prefix && !pathname.startsWith(`${prefix}/`)) return null
    return { tail: pathname.slice(prefix.length), query: new URLSearchParams(rawQuery) }
  }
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

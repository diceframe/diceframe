import {
  PLAYER_OPERATION_BY_NAME,
  PLAYER_OPERATION_SPECS,
  type PeerGameOperation,
} from '@/peer/game/operationRegistry'

export const MUTATING_OPERATIONS = new Set<PeerGameOperation>(
  PLAYER_OPERATION_SPECS.filter(spec => spec.mutating).map(spec => spec.operation),
)

export const COC7_PLAYER_ENCOUNTER_ACTIONS = new Set([
  'combat_melee',
  'combat_defend',
  'combat_firearm',
  'combat_clear_jam',
  'combat_reload',
  'combat_stabilize',
  'combat_pass',
  'chase_move',
  'chase_pass',
])

const LOBBY_DETAIL_FIELDS = [
  'game_key', 'player_access_open', 'player_count', 'max_players',
  'has_room_password', 'world_name', 'scene', 'rule_id', 'solo_mode',
] as const

export const JOIN_CHARACTER_FIELDS = [
  'rule_attrs', 'rule_attrs_total', 'rule_classes',
  'rule_special_stats', 'rule_meta', 'ruleset_runtime',
] as const

const LOBBY_MULTIPLAYER_FIELDS = [
  'state', 'round_number', 'solo_mode', 'player_count', 'max_players',
  'ready_count', 'alive_count', 'active_count', 'away_count', 'ai_count',
  'unclaimed_count', 'can_accept_actions', 'can_advance', 'action_count',
  'pending_action_count', 'player_access_open',
] as const

function lobbyMultiplayer(value: unknown): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  if (!value || typeof value !== 'object' || Array.isArray(value)) return out
  const current = value as Record<string, unknown>
  for (const key of LOBBY_MULTIPLAYER_FIELDS) if (key in current) out[key] = current[key]
  return out
}

export function lobbyDetail(current: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const key of LOBBY_DETAIL_FIELDS) if (key in current) out[key] = current[key]
  if ('multiplayer' in current) out.multiplayer = lobbyMultiplayer(current.multiplayer)
  // The host cannot tell whether an unbound guest knows the room password, so
  // story text stays hidden from it whenever the room has one (same rule as
  // the server's visitor lobby view).
  if (current.has_room_password) delete out.scene
  // Same shape as the server's visitor lobby view (game_queries.lobby_detail).
  out.viewer = { kind: 'outsider' }
  return out
}

/**
 * Sanitize untrusted remote peer payloads using the single declarative
 * `PLAYER_OPERATION_BY_NAME` field whitelist.
 */
export function sanitizePayload(
  operation: PeerGameOperation,
  payload: Record<string, unknown>,
): Record<string, unknown> {
  const spec = PLAYER_OPERATION_BY_NAME[operation]
  const allowed = spec?.allowedFields ?? []
  if (!allowed.length) return {}
  const cleaned: Record<string, unknown> = {}
  for (const field of allowed) {
    if (field in payload) cleaned[field] = payload[field]
  }
  // Session 0 的完整 agreement 只属于 propose；respond 即使夹带该字段也不能
  // 借 P2P 通道改写约定。最终 GM/玩家权限仍由规则运行时验证。
  if (operation === 'ruleset.intent' && cleaned.type !== 'session_zero.propose') {
    delete cleaned.agreement
  }
  if (operation === 'ruleset.intent' && cleaned.type !== 'mechanics.action') {
    delete cleaned.action
    delete cleaned.params
    delete cleaned.action_id
  }
  if (operation === 'coc7.encounter') {
    const rawAction = typeof cleaned.action === 'string' ? cleaned.action.trim().toLowerCase() : ''
    cleaned.action = rawAction
    if (!cleaned.payload || typeof cleaned.payload !== 'object' || Array.isArray(cleaned.payload)) {
      cleaned.payload = {}
    }
  }
  return cleaned
}

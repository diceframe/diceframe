import type { PeerGameOperation } from '@/peer/game/protocol'

export const MUTATING_OPERATIONS = new Set<PeerGameOperation>([
  'player.create',
  'player.rebind',
  'player.away',
  'action.submit',
  'ruleset.intent',
  'ruleset.decision',
  'luck.resolve',
  'check.reveal',
  'payment.resolve',
  'character.update',
  'character.profile',
  'character.rest',
  'character.advancement.apply',
  'roll.resolve',
  'check_modes.request',
  'push.resolve',
  'recovery.request',
  'recovery.claim',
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
 * 对端 payload 字段白名单：只放行各操作实际需要的字段，其余全部剥离。
 * 对端是其他玩家的浏览器，任意 JSON 直通本地 API 会造成越权注入
 * （如 player.create 塞 user_id 冒充他人、character.update 塞 owner 标记）。
 */
const OPERATION_FIELD_WHITELIST: Record<PeerGameOperation, readonly string[]> = {
  'game.detail': [],
  'game.characters': [],
  'game.log': ['page', 'per_page'],
  'game.private_log': [],
  'game.table_talk': [],
  'game.map': [],
  'game.player_context': [],
  'roll.requests': [],
  'check_modes.read': [],
  'check_modes.request': ['expected_revision', 'run_id', 'context_id', 'mode', 'reason'],
  'recovery.read': [],
  'recovery.request': ['run_id', 'operation_id', 'expected_revision', 'kind', 'healer_uid', 'skill_id'],
  'recovery.claim': ['run_id', 'operation_id', 'expected_revision', 'source_id'],
  'push.resolve': ['check_id', 'operation', 'run_id', 'round_number', 'expected_revision', 'reason'],
  'roll.resolve': ['run_id', 'request_id'],
  'player.create': [
    'character_name', 'race', 'class', 'background', 'hp',
    'attributes', 'skills', 'identity', 'portrait', 'ruleset_character',
  ],
  'player.rebind': ['user_id'],
  'player.away': ['away'],
  'action.submit': ['text', 'selected_attribute', 'selected_skill', 'target_text'],
  'kp.question': ['question', 'visibility'],
  'ruleset.actions': [],
  'ruleset.intent': [
    'intent_id', 'type', 'expected_version', 'actor_id', 'target_id', 'target_ids',
    'weapon_ref', 'attack_id', 'spell_ref', 'item_ref', 'slot_level', 'damage_type',
    'two_handed',
    'distance', 'resist_type', 'teleport_distance',
    'decision_id', 'option', 'response', 'comment', 'choice_id', 'enabled', 'text',
    'agreement', 'kind', 'visibility', 'entity_id', 'title', 'summary',
    'proposal_id', 'mode', 'adventure_id',
    'encounter_preset_id', 'encounter_instance_id', 'enemies',
    // 探索宝物表只传 canonical table_ref；掷骰、区间和结果仍由服务端结算。
    'table_ref',
    // 职业特性提供的战斗能力只提交 capability id 与目标；成本与结算仍由
    // 服务端 capability 声明决定，P2P 与 Web 走同一条权威链。
    'capability_id',
  ],
  'ruleset.decision': [
    'intent_id', 'type', 'expected_version', 'decision_id', 'option',
    'response', 'comment', 'choice_id', 'enabled',
  ],
  'luck.resolve': ['check_id', 'spend'],
  'check.reveal': ['check_id'],
  'payment.resolve': ['payment_id', 'accepted'],
  // Guests edit only their profile and spend level-up points (attributes);
  // HP / class / skills and other mechanics are GM authority on the server.
  'character.update': [
    'character_name', 'race', 'background', 'identity', 'portrait', 'attributes',
  ],
  'character.profile': ['character_name', 'portrait', 'profile'],
  'character.rest': [
    'rest', 'hit_dice', 'confirm_elapsed_time', 'expected_revision', 'operation_id',
    // 同调选择属于角色自己的短休/长休声明；容量与引用合法性仍由服务端校验。
    'attunement',
    // 长休结束时可以重排准备法术、提交 Circle of the Land 的地形、以及换掉
    // Spell Mastery 研究的那一项。这里只放行字段，合法候选与替换预算仍由
    // 规则运行时判定。
    'prepared_spells', 'land_terrain', 'free_cast',
  ],
  'character.advancement.preview': ['choices'],
  'character.spells': [],
  'character.advancement.apply': ['choices', 'expected_revision', 'operation_id'],
}

export function sanitizePayload(
  operation: PeerGameOperation,
  payload: Record<string, unknown>,
): Record<string, unknown> {
  const allowed = OPERATION_FIELD_WHITELIST[operation] ?? []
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
  return cleaned
}

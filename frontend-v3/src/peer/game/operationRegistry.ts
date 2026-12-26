/**
 * Single declarative source of truth for all player-accessible game operations
 * across HTTP and P2P transports (HANDOFF §4.2, T14 coverage gate).
 */

export type PeerGameOperation =
  | 'game.detail' | 'game.characters' | 'game.character_cards' | 'game.log'
  | 'game.private_log' | 'game.table_talk' | 'game.speech.read' | 'game.speech.send'
  | 'game.map' | 'game.player_context' | 'game.adventure' | 'game.gameplay_view'
  | 'game.gameplay_action' | 'game.profile.read' | 'game.profile.action'
  | 'game.sheet_proposals' | 'game.travel.options' | 'game.travel.request'
  | 'roll.requests' | 'roll.quick' | 'roll.resolve'
  | 'check_modes.read' | 'check_modes.request'
  | 'recovery.read' | 'recovery.request' | 'recovery.claim'
  | 'player.create' | 'player.rebind' | 'player.away'
  | 'action.submit' | 'kp.question'
  | 'ruleset.actions' | 'ruleset.intent' | 'ruleset.decision' | 'combat.action'
  | 'tactical.scenes' | 'tactical.scene' | 'tactical.scene.detail' | 'tactical.token.move'
  | 'luck.resolve' | 'check.reveal' | 'push.resolve' | 'payment.resolve'
  | 'character.update' | 'character.profile' | 'character.rest' | 'character.rest.options'
  | 'character.ritual' | 'character.ritual.options' | 'character.spells'
  | 'character.advancement.preview' | 'character.advancement.apply'
  | 'asset.read'

export type PeerCapabilityGroup =
  | 'core' | 'rolls' | 'chat' | 'cards' | 'ruleset' | 'tactical' | 'assets' | 'sse_events'

export interface PlayerOperationSpec {
  readonly operation: PeerGameOperation
  readonly method: 'GET' | 'POST' | 'PUT' | 'PATCH'
  readonly routePattern: string
  readonly mutating: boolean
  readonly requiresActor: boolean
  readonly capability: PeerCapabilityGroup
  readonly allowedFields: readonly string[]
  readonly priority?: 'high' | 'low'
}

export interface DegradedPlayerOperation {
  readonly method: 'GET' | 'POST' | 'PUT' | 'PATCH'
  readonly routePattern: string
  readonly reason: string
  readonly degradation: string
}

const op = (
  operation: PeerGameOperation,
  method: 'GET' | 'POST' | 'PUT' | 'PATCH',
  routePattern: string,
  capability: PeerCapabilityGroup,
  allowedFields: readonly string[] = [],
  opts: { mutating?: boolean; requiresActor?: boolean; priority?: 'high' | 'low' } = {},
): PlayerOperationSpec => ({
  operation,
  method,
  routePattern,
  capability,
  allowedFields,
  mutating: opts.mutating ?? method !== 'GET',
  requiresActor: opts.requiresActor ?? true,
  priority: opts.priority,
})

export const PLAYER_OPERATION_SPECS: readonly PlayerOperationSpec[] = [
  op('game.detail', 'GET', '', 'core', [], { requiresActor: false }),
  op('game.characters', 'GET', '/characters', 'core', [], { requiresActor: false }),
  op('game.character_cards', 'GET', '/character-cards', 'cards', [], { requiresActor: false }),
  op('game.log', 'GET', '/log', 'core', ['page', 'per_page']),
  op('game.private_log', 'GET', '/private-log', 'core'),
  op('game.table_talk', 'GET', '/table-talk', 'chat'),
  op('game.speech.read', 'GET', '/speech', 'chat', ['since']),
  op('game.speech.send', 'POST', '/say', 'chat', ['text', 'mode', 'audience']),
  op('game.map', 'GET', '/map', 'core'),
  op('game.player_context', 'GET', '/player-context', 'core', [], { requiresActor: false }),
  op('game.adventure', 'GET', '/adventure', 'core'),
  op('game.gameplay_view', 'GET', '/gameplay-view', 'ruleset'),
  op('game.gameplay_action', 'POST', '/gameplay-actions/:action', 'ruleset', [
    'action_name', 'expected_revision', 'operation_id', 'choice_id', 'option', 'text', 'target_id', 'payload', 'mode',
  ]),
  op('game.profile.read', 'GET', '/profile', 'ruleset'),
  op('game.profile.action', 'POST', '/profile/actions', 'ruleset', ['action', 'payload', 'expected_revision', 'operation_id']),
  op('game.sheet_proposals', 'GET', '/sheet-proposals', 'core'),
  op('game.travel.options', 'GET', '/travel/options', 'ruleset'),
  op('game.travel.request', 'POST', '/travel/request', 'ruleset', [
    'option_id', 'destination', 'pace', 'reason', 'expected_revision', 'operation_id', 'route_id', 'mode',
  ]),
  op('roll.requests', 'GET', '/roll-requests', 'rolls'),
  op('roll.quick', 'POST', '/roll-requests/quick', 'rolls', [
    'expression', 'formula', 'dice', 'label', 'reason', 'purpose',
    'visibility', 'secret', 'modifier', 'bonus', 'advantage', 'disadvantage', 'run_id', 'operation_id',
  ]),
  op('roll.resolve', 'POST', '/roll-requests/:id/roll', 'rolls', ['run_id', 'request_id']),
  op('check_modes.read', 'GET', '/check-modes', 'rolls'),
  op('check_modes.request', 'POST', '/check-modes/seats/:uid/request', 'rolls', [
    'expected_revision', 'run_id', 'context_id', 'mode', 'reason',
  ]),
  op('recovery.read', 'GET', '/recovery', 'ruleset'),
  op('recovery.request', 'POST', '/recovery/request', 'ruleset', [
    'run_id', 'operation_id', 'expected_revision', 'kind', 'healer_uid', 'skill_id',
  ]),
  op('recovery.claim', 'POST', '/recovery/claim', 'ruleset', ['run_id', 'operation_id', 'expected_revision', 'source_id']),
  op('player.create', 'POST', '/players', 'core', [
    'character_name', 'race', 'class', 'background', 'hp',
    'attributes', 'skills', 'identity', 'portrait', 'ruleset_character',
  ], { requiresActor: false }),
  op('player.rebind', 'POST', '/_internal/rebind', 'core', ['user_id'], { requiresActor: false }),
  op('player.away', 'POST', '/players/:uid/away', 'core', ['away']),
  op('action.submit', 'POST', '/action', 'core', ['text', 'selected_attribute', 'selected_skill', 'target_text', 'operation_id']),
  op('kp.question', 'POST', '/kp-question', 'chat', ['question', 'visibility'], { mutating: false }),
  op('ruleset.actions', 'GET', '/available-actions', 'ruleset'),
  op('ruleset.intent', 'POST', '/intents', 'ruleset', [
    'intent_id', 'type', 'expected_version', 'actor_id', 'target_id', 'target_ids',
    'weapon_ref', 'attack_id', 'spell_ref', 'item_ref', 'slot_level', 'damage_type',
    'two_handed', 'distance', 'resist_type', 'teleport_distance',
    'decision_id', 'option', 'response', 'comment', 'choice_id', 'enabled', 'text',
    'agreement', 'kind', 'visibility', 'entity_id', 'title', 'summary',
    'proposal_id', 'mode', 'adventure_id', 'encounter_preset_id', 'encounter_instance_id', 'enemies',
    'table_ref', 'capability_id',
  ]),
  op('ruleset.decision', 'POST', '/decisions/:id', 'ruleset', [
    'intent_id', 'type', 'expected_version', 'decision_id', 'option', 'response', 'comment', 'choice_id', 'enabled',
  ]),
  op('combat.action', 'POST', '/combat/action', 'tactical', [
    'intent_id', 'action_id', 'actor_id', 'target_id', 'target_ids', 'expected_version', 'options', 'params', 'mode', 'item_ref', 'spell_ref',
  ]),
  op('tactical.scenes', 'GET', '/tactical-scenes', 'tactical'),
  op('tactical.scene', 'GET', '/tactical-scene', 'tactical'),
  op('tactical.scene.detail', 'GET', '/tactical-scenes/:sceneId', 'tactical', ['scene_id']),
  op('tactical.token.move', 'PATCH', '/tactical-scenes/:sceneId/placeables/tokens/:tokenId', 'tactical', [
    'scene_id', 'token_id', 'placeable', 'expected_revision',
  ]),
  op('luck.resolve', 'POST', '/checks/:id/luck', 'rolls', ['check_id', 'spend']),
  op('check.reveal', 'POST', '/checks/:id/reveal', 'rolls', ['check_id']),
  op('push.resolve', 'POST', '/checks/:id/push/:op', 'rolls', ['check_id', 'operation', 'run_id', 'round_number', 'expected_revision', 'reason']),
  op('payment.resolve', 'POST', '/payments/:id', 'core', ['payment_id', 'accepted']),
  op('character.update', 'PUT', '/character/:uid', 'core', ['character_name', 'race', 'background', 'identity', 'portrait', 'attributes']),
  op('character.profile', 'PATCH', '/character/:uid/profile', 'core', ['character_name', 'portrait', 'profile']),
  op('character.rest', 'POST', '/character/:uid/rest', 'ruleset', [
    'rest', 'hit_dice', 'confirm_elapsed_time', 'expected_revision', 'operation_id',
    'attunement', 'prepared_spells', 'land_terrain', 'free_cast',
  ]),
  op('character.rest.options', 'GET', '/character/:uid/rest/options', 'ruleset'),
  op('character.ritual', 'POST', '/character/:uid/ritual', 'ruleset', ['spell_ref', 'expected_revision', 'operation_id']),
  op('character.ritual.options', 'GET', '/character/:uid/ritual/options', 'ruleset'),
  op('character.spells', 'GET', '/character/:uid/spells', 'ruleset'),
  op('character.advancement.preview', 'POST', '/character/:uid/advancement/preview', 'ruleset', ['choices'], { mutating: false }),
  op('character.advancement.apply', 'POST', '/character/:uid/advancement/apply', 'ruleset', ['choices', 'expected_revision', 'operation_id']),
  op('asset.read', 'GET', '/_asset', 'assets', ['kind', 'asset_id'], { priority: 'low' }),
] as const

export const EXPLICIT_DEGRADED_OPERATIONS: readonly DegradedPlayerOperation[] = [
  { method: 'POST', routePattern: '/speech', reason: 'audio_synthesis_host_bandwidth', degradation: 'Uses local/browser TTS instead of streaming host audio binary over P2P.' },
  { method: 'POST', routePattern: '/avatars', reason: 'multipart_binary_upload', degradation: 'Uses character.profile with bounded data URLs instead of raw multipart upload.' },
  { method: 'POST', routePattern: '/sse-ticket', reason: 'p2p_data_channel_events', degradation: 'Live seat-scoped updates arrive over the P2P game.event channel.' },
  { method: 'GET', routePattern: '/sse', reason: 'p2p_data_channel_events', degradation: 'Live seat-scoped updates arrive over the P2P game.event channel.' },
]

export const PLAYER_OPERATION_BY_NAME: Readonly<Record<PeerGameOperation, PlayerOperationSpec>> =
  Object.fromEntries(PLAYER_OPERATION_SPECS.map(spec => [spec.operation, spec])) as Record<
    PeerGameOperation,
    PlayerOperationSpec
  >

export const ALL_PEER_CAPABILITIES: readonly PeerCapabilityGroup[] = [
  'core', 'rolls', 'chat', 'cards', 'ruleset', 'tactical', 'assets', 'sse_events',
]

export const MAX_PEER_ASSET_BYTES = 1_500_000
export const ALLOWED_PEER_ASSET_KINDS = new Set([
  'avatars', 'scene-image', 'map-background-asset', 'generated-images',
])

/**
 * Single declarative source of truth for all player-accessible game operations
 * across HTTP and P2P transports (HANDOFF §4.2, T14 coverage gate).
 */

export type PeerGameOperation =
  | 'game.detail' | 'game.characters' | 'game.character_cards' | 'game.log'
  | 'game.private_log' | 'game.table_talk' | 'game.speech.read' | 'game.speech.send'
  | 'game.map' | 'game.multiplayer' | 'game.player_context' | 'game.adventure' | 'game.run_story'
  | 'game.gameplay_view' | 'game.gameplay_action' | 'game.gameplay_slot'
  | 'game.profile.read' | 'game.profile.action'
  | 'game.sheet_proposals' | 'game.travel.options' | 'game.travel.request'
  | 'game.generated_images' | 'game.storyboard'
  | 'game.plugin_rulebooks' | 'game.plugin_rulebook'
  | 'roll.requests' | 'roll.quick' | 'roll.resolve'
  | 'check_modes.read' | 'check_modes.request'
  | 'recovery.read' | 'recovery.request' | 'recovery.claim'
  | 'player.create' | 'player.rebind' | 'player.away'
  | 'action.submit' | 'kp.question' | 'kp.negotiate' | 'kp.negotiate_adopt'
  | 'ruleset.actions' | 'ruleset.views' | 'ruleset.intent' | 'ruleset.decision' | 'combat.action'
  | 'tactical.scenes' | 'tactical.scene' | 'tactical.scene.detail' | 'tactical.token.move'
  | 'luck.resolve' | 'check.reveal' | 'push.resolve' | 'payment.create' | 'payment.resolve'
  | 'character.update' | 'character.profile' | 'character.sheet_proposal'
  | 'character.rest' | 'character.rest.options'
  | 'character.ritual' | 'character.ritual.options' | 'character.spells'
  | 'character.advancement.preview' | 'character.advancement.apply'
  | 'investigation.read' | 'investigation.notes' | 'investigation.hypotheses' | 'investigation.preview' | 'investigation.share'
  | 'perception.read' | 'perception.mode' | 'coc7.status' | 'coc7.carryover' | 'coc7.combined' | 'coc7.contacts' | 'coc7.encounter'
  | 'party.read' | 'party.send'
  | 'game.epilogue' | 'puzzle.read' | 'puzzle.attempt'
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
  op('game.multiplayer', 'GET', '/multiplayer', 'core'),
  op('game.player_context', 'GET', '/player-context', 'core', [], { requiresActor: false }),
  op('game.adventure', 'GET', '/adventure', 'core'),
  op('game.run_story', 'GET', '/run-story', 'core'),
  op('game.gameplay_view', 'GET', '/gameplay-view', 'ruleset'),
  op('game.gameplay_action', 'POST', '/gameplay-actions/:action', 'ruleset', [
    'action_name', 'expected_revision', 'operation_id', 'choice_id', 'option', 'text', 'target_id', 'payload', 'mode',
  ]),
  op('game.gameplay_slot', 'GET', '/gameplay-slots/:slot', 'ruleset', ['slot']),
  op('game.profile.read', 'GET', '/profile', 'ruleset'),
  op('game.profile.action', 'POST', '/profile/actions', 'ruleset', ['action', 'payload', 'expected_revision', 'operation_id']),
  op('game.sheet_proposals', 'GET', '/sheet-proposals', 'core'),
  op('game.travel.options', 'GET', '/travel/options', 'ruleset'),
  op('game.travel.request', 'POST', '/travel/request', 'ruleset', [
    'option_id', 'destination', 'pace', 'reason', 'expected_revision', 'operation_id', 'route_id', 'mode',
  ]),
  op('game.generated_images', 'GET', '/generated-images', 'assets'),
  op('game.storyboard', 'GET', '/generated-images/storyboard', 'assets'),
  op('game.plugin_rulebooks', 'GET', '/plugins/:pluginId/rulebooks', 'ruleset', ['plugin_id']),
  op('game.plugin_rulebook', 'GET', '/plugins/:pluginId/rulebooks/:entryId', 'ruleset', ['plugin_id', 'entry_id']),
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
  op('kp.negotiate', 'POST', '/kp-negotiate', 'chat', ['text', 'message', 'topic', 'proposal', 'visibility'], { mutating: false }),
  op('kp.negotiate_adopt', 'POST', '/kp-negotiate/adopt', 'chat', ['negotiation_id', 'proposal_id', 'text', 'expected_revision', 'operation_id']),
  op('ruleset.actions', 'GET', '/available-actions', 'ruleset'),
  op('ruleset.views', 'GET', '/views', 'ruleset', ['surface', 'language']),
  op('ruleset.intent', 'POST', '/intents', 'ruleset', [
    'intent_id', 'type', 'expected_version', 'actor_id', 'target_id', 'target_ids',
    'weapon_ref', 'attack_id', 'spell_ref', 'spell', 'item_ref', 'slot_level', 'damage_type',
    'two_handed', 'distance', 'resist_type', 'teleport_distance',
    'decision_id', 'option', 'response', 'comment', 'choice_id', 'enabled', 'text',
    'agreement', 'kind', 'visibility', 'entity_id', 'title', 'summary',
    'proposal_id', 'mode', 'adventure_id', 'encounter_preset_id', 'encounter_instance_id', 'enemies',
    'table_ref', 'capability_id', 'branch', 'replicate', 'wish_text', 'remove_condition',
    'casting_time_mode',
    'action', 'params', 'action_id', 'value',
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
  op('payment.create', 'POST', '/payments', 'core', ['amount', 'reason', 'items']),
  op('payment.resolve', 'POST', '/payments/:id', 'core', ['payment_id', 'accepted']),
  op('character.update', 'PUT', '/character/:uid', 'core', ['character_name', 'race', 'background', 'identity', 'portrait', 'attributes']),
  op('character.profile', 'PATCH', '/character/:uid/profile', 'core', ['character_name', 'portrait', 'profile']),
  op('character.sheet_proposal', 'POST', '/character/:uid/sheet-proposals', 'core', ['changes', 'reason', 'summary', 'field', 'value', 'expected_revision', 'operation_id']),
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
  op('investigation.read', 'GET', '/investigation', 'core'),
  op('investigation.notes', 'POST', '/investigation/notes', 'core', ['item_id', 'text']),
  op('investigation.hypotheses', 'POST', '/investigation/hypotheses', 'core', ['text', 'supporting_item_ids']),
  op('investigation.preview', 'POST', '/investigation/share/preview', 'core', ['recipient_uid', 'item_id', 'facet_ids'], { mutating: false }),
  op('investigation.share', 'POST', '/investigation/share', 'core', ['recipient_uid', 'item_id', 'facet_ids', 'expected_recipient_character_id', 'delivery_id']),
  op('perception.read', 'GET', '/perception', 'core'),
  op('perception.mode', 'POST', '/perception/readable-mode', 'core', ['enabled']),
  op('coc7.status', 'GET', '/coc7/status', 'ruleset'),
  op('coc7.carryover', 'GET', '/coc7/carryover/:uid', 'ruleset'),
  op('coc7.combined', 'POST', '/coc7/combined-roll', 'ruleset', ['skill_keys', 'mode', 'difficulty', 'label']),
  op('coc7.contacts', 'POST', '/coc7/contacts', 'ruleset', ['domain', 'tier', 'preferred_skill', 'contact_name']),
  op('coc7.encounter', 'POST', '/coc7/encounter', 'ruleset', ['action', 'payload']),
  op('party.read', 'GET', '/party-splits', 'core'),
  op('party.send', 'POST', '/party-splits/messages', 'chat', ['recipient_uid', 'text', 'channel', 'delay_minutes']),
  op('game.epilogue', 'GET', '/epilogue', 'core'),
  op('puzzle.read', 'GET', '/puzzles', 'core'),
  op('puzzle.attempt', 'POST', '/puzzles/:id/attempt', 'core', ['puzzle_id', 'answer']),
  op('asset.read', 'GET', '/_asset', 'assets', ['kind', 'asset_id'], { priority: 'low' }),
] as const

export const EXPLICIT_DEGRADED_OPERATIONS: readonly DegradedPlayerOperation[] = [
  { method: 'POST', routePattern: '/speech', reason: 'audio_synthesis_host_bandwidth', degradation: 'Uses local/browser TTS instead of streaming host audio binary over P2P.' },
  { method: 'POST', routePattern: '/avatars', reason: 'multipart_binary_upload', degradation: 'Uses character.profile with bounded data URLs instead of raw multipart upload.' },
  { method: 'POST', routePattern: '/sse-ticket', reason: 'p2p_data_channel_events', degradation: 'Live seat-scoped updates arrive over the P2P game.event channel.' },
  { method: 'GET', routePattern: '/sse', reason: 'p2p_data_channel_events', degradation: 'Live seat-scoped updates arrive over the P2P game.event channel.' },
  { method: 'POST', routePattern: '/verify-room-password', reason: 'http_share_only', degradation: 'P2P guests authenticate with per-seat cryptographic seatProof.' },
  { method: 'POST', routePattern: '/seat-token/claim', reason: 'http_share_only', degradation: 'P2P guests never receive HTTP seat tokens; host binds peerId directly.' },
  { method: 'GET', routePattern: '/ai-seats', reason: 'host_gm_only', degradation: 'AI seat management remains host-only.' },
  { method: 'PUT', routePattern: '/ai-seats/defaults', reason: 'host_gm_only', degradation: 'AI seat management remains host-only.' },
  { method: 'PUT', routePattern: '/ai-seats/seats/:uid', reason: 'host_gm_only', degradation: 'AI seat management remains host-only.' },
  { method: 'POST', routePattern: '/ai-seats/seats/:uid/retry', reason: 'host_gm_only', degradation: 'AI seat retry remains host-only.' },
  { method: 'POST', routePattern: '/players/:uid/control', reason: 'host_gm_only', degradation: 'Seat control handover remains host-only.' },
  { method: 'POST', routePattern: '/players/:uid/seat-token', reason: 'host_gm_only', degradation: 'HTTP seat token issuance remains host-only.' },
  { method: 'POST', routePattern: '/character/:uid/adopt-card', reason: 'host_gm_only', degradation: 'Card adoption overrides remain host-only.' },
  { method: 'POST', routePattern: '/character/:uid/gm-adjust', reason: 'host_gm_only', degradation: 'GM character adjustments remain host-only.' },
  { method: 'POST', routePattern: '/character/:uid/rest/pause', reason: 'host_gm_only', degradation: 'Rest pause controls remain host-only.' },
  { method: 'POST', routePattern: '/character/:uid/rest/resume', reason: 'host_gm_only', degradation: 'Rest resume controls remain host-only.' },
  { method: 'POST', routePattern: '/checks/:id/push/offer', reason: 'host_gm_only', degradation: 'Keeper push offers require the host.' },
  { method: 'POST', routePattern: '/checks/:id/push/reject', reason: 'host_gm_only', degradation: 'Keeper push rejections require the host.' },
  { method: 'POST', routePattern: '/check-modes/seats/:uid/:action', reason: 'host_gm_only', degradation: 'Only /request is bridged to guests; GM approval/override remains host-only.' },
  { method: 'POST', routePattern: '/roll-requests', reason: 'host_gm_only', degradation: 'Creating roll requests remains host-only; guests use /roll-requests/quick and /roll.' },
  { method: 'POST', routePattern: '/roll-requests/:id/cancel', reason: 'host_gm_only', degradation: 'Cancelling roll requests remains host-only.' },
  { method: 'POST', routePattern: '/scene-image', reason: 'host_gm_only', degradation: 'Scene image publishing remains host-only.' },
  { method: 'POST', routePattern: '/generated-images', reason: 'host_gm_only', degradation: 'AI image generation remains host-only.' },
  { method: 'POST', routePattern: '/generated-images/current-round', reason: 'host_gm_only', degradation: 'AI image generation remains host-only.' },
  { method: 'POST', routePattern: '/generated-images/prompt/preview', reason: 'host_gm_only', degradation: 'AI image prompt preview remains host-only.' },
  { method: 'POST', routePattern: '/generated-images/:id/map-background', reason: 'host_gm_only', degradation: 'Map background publishing remains host-only.' },
  { method: 'POST', routePattern: '/generated-images/storyboard/analyze', reason: 'host_gm_only', degradation: 'Storyboard analysis remains host-only.' },
  { method: 'GET', routePattern: '/run-story/export', reason: 'download_blob_over_p2p', degradation: 'Run recap JSON export download is served over host/HTTP sessions.' },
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

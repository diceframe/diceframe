export interface GameSsePayload {
  type?: string
  event_type?: string
  text?: string
  reason?: string
  story?: unknown
  state_version?: number
  error_code?: string
  needs_room_password?: boolean
}

export type GameSseEffect = 'baseline' | 'narration-delta' | 'narration-reset' | 'story-update' | 'refresh'

/**
 * An SSE baseline establishes the cursor for reconciling the first HTTP snapshot.
 */
export function gameSseEffect(payload: GameSsePayload | null): GameSseEffect {
  const type = payload?.type || payload?.event_type || ''
  if (type === 'baseline') return 'baseline'
  if (type === 'narration_delta') return 'narration-delta'
  if (type === 'narration_reset') return 'narration-reset'
  if (type === 'story_update') return 'story-update'
  return 'refresh'
}

export function updatedGameSseCursor(current: string, eventId: string): string {
  return eventId || current
}

export type GameRefreshScope = 'detail' | 'players' | 'log' | 'private' | 'tableTalk' | 'map' | 'lore' | 'gameplay' | 'travel'

// Narrow events only refetch the projections they mutate. Unknown event types
// fall back to full refresh (undefined), and `null` marks events that do not
// require a core play-state refetch (e.g. tactical_scene_updated, heartbeat).
const NARROW_SCOPES: Record<string, GameRefreshScope[] | null> = {
  table_talk_changed: ['tableTalk'],
  table_speech_changed: ['tableTalk'],
  check_revealed: ['log'],
  manual_roll_requests_changed: ['detail', 'log'],
  table_settings_changed: ['detail', 'players', 'log'],
  combat_state_changed: ['detail', 'players', 'log', 'gameplay'],
  round_checks_changed: ['detail'],
  round_failed: ['detail'],
  ruleset_state_changed: ['detail', 'players', 'log', 'gameplay', 'travel'],
  run_story_changed: ['detail'],
  story_settings_changed: ['detail'],
  public_actions: ['detail'],
  state: ['detail', 'players'],
  players: ['detail', 'players'],
  private: ['private'],
  private_reset: ['private'],
  tactical_scene_updated: null,
  heartbeat: null,
}

export function gameSseRefreshScope(type: string): GameRefreshScope[] | null | undefined {
  return Object.prototype.hasOwnProperty.call(NARROW_SCOPES, type) ? NARROW_SCOPES[type] : undefined
}

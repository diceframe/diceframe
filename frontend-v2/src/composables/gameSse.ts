export interface GameSsePayload {
  type?: string
  text?: string
  story?: unknown
  state_version?: number
}

export type GameSseEffect = 'baseline' | 'narration-delta' | 'narration-reset' | 'story-update' | 'refresh'

/**
 * SSE baseline 只确认“HTTP 首次快照之后从哪里继续”，不得再触发一次完整刷新。
 * 其余公开/私有状态事件仍统一走 useGame 的合并刷新，避免各组件解释存档结构。
 */
export function gameSseEffect(payload: GameSsePayload | null): GameSseEffect {
  const type = payload?.type || ''
  if (type === 'baseline') return 'baseline'
  if (type === 'narration_delta') return 'narration-delta'
  if (type === 'narration_reset') return 'narration-reset'
  if (type === 'story_update') return 'story-update'
  return 'refresh'
}

export function updatedGameSseCursor(current: string, eventId: string): string {
  return eventId || current
}

export type GameRefreshScope = 'detail' | 'players' | 'log' | 'private' | 'tableTalk' | 'map' | 'lore'

// Narrow events only refetch the projections they mutate. Events that touch
// `log`/`players` as well as `detail` must list every projection the backend
// rewrites, otherwise the timeline or roster silently goes stale. Unknown event
// types stay on the full-refresh path (undefined), and `null` marks events that
// carry no useGame-owned data.
const NARROW_SCOPES: Record<string, GameRefreshScope[] | null> = {
  table_talk_changed: ['tableTalk'],
  check_revealed: ['log'],
  manual_roll_requests_changed: ['detail', 'log'],
  table_settings_changed: ['detail', 'players', 'log'],
  combat_state_changed: ['detail', 'players', 'log'],
  ruleset_state_changed: ['detail', 'players', 'log'],
  run_story_changed: ['detail'],
  story_settings_changed: ['detail'],
  tactical_scene_updated: null,
  heartbeat: null,
}

export function gameSseRefreshScope(type: string): GameRefreshScope[] | null | undefined {
  // `hasOwn` (not `in`): inherited Object keys such as `constructor` must still
  // fall back to a full refresh instead of being treated as a scope list.
  return Object.prototype.hasOwnProperty.call(NARROW_SCOPES, type) ? NARROW_SCOPES[type] : undefined
}

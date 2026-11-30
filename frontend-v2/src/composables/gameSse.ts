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

// 窄事件只刷新受影响的接口；未登记的事件保持全量刷新兜底，
// 避免前端猜测存档结构。null 表示该事件不携带 useGame 持有的数据。
const NARROW_SCOPES: Record<string, GameRefreshScope[] | null> = {
  table_talk_changed: ['tableTalk'],
  check_revealed: ['log'],
  manual_roll_requests_changed: ['detail'],
  table_settings_changed: ['detail', 'players'],
  combat_state_changed: ['detail'],
  ruleset_state_changed: ['detail', 'players'],
  run_story_changed: ['detail'],
  story_settings_changed: ['detail'],
  tactical_scene_updated: null,
  heartbeat: null,
}

export function gameSseRefreshScope(type: string): GameRefreshScope[] | null | undefined {
  return type in NARROW_SCOPES ? NARROW_SCOPES[type] : undefined
}

/**
 * 创建冒险向导的分区底板样式：每个独立设置块（世界观、冒险信息、规则、资料、
 * 队伍、偏好等）各自成块，让层次一目了然。内部卡片继续使用 `--bg-surface-2`，
 * 与底板 `--bg-surface-1` 形成对比。
 */
export const CREATE_SECTION_PANEL_CLASS =
  'rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-4 sm:p-5'

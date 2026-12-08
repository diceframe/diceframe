import { ref, watch } from 'vue'

const STORAGE_KEY = 'df_play_cinema_mode'

/**
 * 阅读（影院）模式的本地偏好：跨进入对局保留。
 * 纯表现层开关：不改变任何投影、动作或权威状态。
 */
export function useCinemaMode() {
  const enabled = ref(false)
  try {
    if (typeof localStorage !== 'undefined') enabled.value = localStorage.getItem(STORAGE_KEY) === '1'
  } catch { /* 存储不可用时保持默认关闭 */ }
  watch(enabled, value => {
    try {
      if (typeof localStorage !== 'undefined') localStorage.setItem(STORAGE_KEY, value ? '1' : '0')
    } catch { /* ignore */ }
  })
  function toggle() { enabled.value = !enabled.value }
  /** Leave reading mode before running a chrome action that needs the panels. */
  function exitAnd(action: () => void) {
    enabled.value = false
    action()
  }
  return { enabled, toggle, exitAnd }
}
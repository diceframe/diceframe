/** 平台键位与输入设备探测：Composer 快捷键提示共用。 */

/** 主修饰键的显示名：macOS 用 ⌘，其余 Ctrl。 */
export function primaryModifierLabel(): string {
  if (typeof navigator === 'undefined') return 'Ctrl'
  return /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent) ? '⌘' : 'Ctrl'
}

/** 当前是否精确指针设备（桌面鼠标/触控板）；触屏设备没有物理键盘提示的必要。 */
export function hasFinePointer(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia('(pointer: fine)').matches
}
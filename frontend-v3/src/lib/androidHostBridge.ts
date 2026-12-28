/** Typed bridge to the embedded Android APK host (`window.__DF_ANDROID__`). */

export interface AndroidHostBridge {
  getHostInfo?: () => string
  checkApkUpdate?: () => void
  openHostMenu?: () => void
  resetUiBundle?: () => void
  openHandoffSync?: () => void
  syncSystemBars?: (bgHex: string, isLight: boolean) => void
}

declare global {
  interface Window {
    __DF_ANDROID__?: AndroidHostBridge
  }
}

export function getAndroidHostBridge(): AndroidHostBridge | null {
  if (typeof window === 'undefined') return null
  const bridge = window.__DF_ANDROID__
  return bridge && typeof bridge === 'object' ? bridge : null
}

export function isAndroidApkHost(): boolean {
  const bridge = getAndroidHostBridge()
  return Boolean(bridge && typeof bridge.checkApkUpdate === 'function')
}

export function triggerAndroidApkUpdate(): boolean {
  const bridge = getAndroidHostBridge()
  if (!bridge || typeof bridge.checkApkUpdate !== 'function') return false
  bridge.checkApkUpdate()
  return true
}

export function openAndroidHostMenu(): boolean {
  const bridge = getAndroidHostBridge()
  if (!bridge || typeof bridge.openHostMenu !== 'function') return false
  bridge.openHostMenu()
  return true
}

import { extractFilename } from '@/api/client'

interface AndroidFileSaveBridge {
  saveBase64File?: (filename: string, mimeType: string, base64Data: string) => void
}

function getAndroidFileSaveBridge(): AndroidFileSaveBridge | null {
  if (typeof window === 'undefined') return null
  const host = (window as Window & { __DF_ANDROID__?: AndroidFileSaveBridge }).__DF_ANDROID__
  return host && typeof host.saveBase64File === 'function' ? host : null
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = ''
  const chunkSize = 0x8000
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize))
  }
  return btoa(binary)
}

const MAX_ANDROID_BASE64_BRIDGE_BYTES = 48 * 1024 * 1024

async function saveViaAndroidHost(
  bridge: AndroidFileSaveBridge,
  blob: Blob,
  filename: string,
): Promise<boolean> {
  if (typeof bridge.saveBase64File !== 'function') return false
  if (blob.size > MAX_ANDROID_BASE64_BRIDGE_BYTES) {
    throw new Error(`Export exceeds ${Math.round(MAX_ANDROID_BASE64_BRIDGE_BYTES / (1024 * 1024))}MB Android bridge limit`)
  }
  const buffer = await blob.arrayBuffer()
  const base64 = bytesToBase64(new Uint8Array(buffer))
  bridge.saveBase64File(filename, blob.type || 'application/octet-stream', base64)
  return true
}

function triggerBrowserAnchorDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  try {
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.style.display = 'none'
    document.body.appendChild(a)
    a.click()
    a.remove()
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}

export function downloadBlob(blob: Blob, filename: string): void {
  const androidBridge = getAndroidFileSaveBridge()
  if (androidBridge) {
    void saveViaAndroidHost(androidBridge, blob, filename).catch(() => {
      triggerBrowserAnchorDownload(blob, filename)
    })
    return
  }
  triggerBrowserAnchorDownload(blob, filename)
}

export async function downloadResponse(res: Response, fallbackName: string): Promise<string> {
  const filename = extractFilename(res, fallbackName)
  const blob = await res.blob()
  const androidBridge = getAndroidFileSaveBridge()
  if (androidBridge) {
    await saveViaAndroidHost(androidBridge, blob, filename)
  } else {
    triggerBrowserAnchorDownload(blob, filename)
  }
  return filename
}

function resolveClipboardFallbackHost(): HTMLElement {
  const active = document.activeElement
  if (active instanceof HTMLElement) {
    const trapped = active.closest<HTMLElement>('[role="dialog"], dialog, [data-reka-popper-content-wrapper]')
    if (trapped) return trapped
  }
  const openDialog = document.querySelector<HTMLElement>('[role="dialog"][data-state="open"], dialog[open]')
  return openDialog || document.body
}

export async function copyToClipboard(text: string): Promise<boolean> {
  if (!text) return false
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch { /* fall through to textarea fallback */ }
  try {
    const prevFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const host = resolveClipboardFallbackHost()
    const el = document.createElement('textarea')
    el.value = text
    el.setAttribute('readonly', '')
    el.setAttribute('aria-hidden', 'true')
    el.style.position = 'fixed'
    el.style.top = '0'
    el.style.left = '0'
    el.style.width = '1px'
    el.style.height = '1px'
    el.style.opacity = '0'
    el.style.pointerEvents = 'none'
    host.appendChild(el)
    try {
      el.focus({ preventScroll: true })
      el.select()
      el.setSelectionRange(0, text.length)
      return document.execCommand('copy')
    } finally {
      el.remove()
      if (prevFocus && prevFocus.isConnected) {
        prevFocus.focus({ preventScroll: true })
      }
    }
  } catch {
    return false
  }
}

export async function fileToRawBase64(file: File, maxBytes = 12 * 1024 * 1024): Promise<string> {
  if (file.size > maxBytes) {
    throw new Error(`File exceeds ${Math.round(maxBytes / (1024 * 1024))}MB limit`)
  }
  const buffer = await file.arrayBuffer()
  return bytesToBase64(new Uint8Array(buffer))
}

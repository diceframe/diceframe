import { extractFilename } from '@/api/client'

export function downloadBlob(blob: Blob, filename: string): void {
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

export async function downloadResponse(res: Response, fallbackName: string): Promise<string> {
  const filename = extractFilename(res, fallbackName)
  const blob = await res.blob()
  downloadBlob(blob, filename)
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
  const bytes = new Uint8Array(buffer)
  let binary = ''
  const chunkSize = 0x8000
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize))
  }
  return btoa(binary)
}

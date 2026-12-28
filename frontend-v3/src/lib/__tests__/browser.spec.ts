import { afterEach, describe, expect, it, vi } from 'vitest'
import { copyToClipboard, downloadBlob, downloadResponse } from '../browser'

describe('copyToClipboard', () => {
  afterEach(() => {
    document.body.innerHTML = ''
    vi.restoreAllMocks()
  })

  it('mounts fallback textarea inside an open dialog focus-trap container when navigator.clipboard is unavailable', async () => {
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true })
    const dialog = document.createElement('div')
    dialog.setAttribute('role', 'dialog')
    dialog.setAttribute('data-state', 'open')
    const button = document.createElement('button')
    dialog.appendChild(button)
    document.body.appendChild(dialog)
    button.focus()

    let observedParent: HTMLElement | null = null
    const execSpy = vi.fn(() => {
      const ta = dialog.querySelector('textarea')
      observedParent = ta?.parentElement || null
      return Boolean(ta && ta.value === 'http://192.168.1.10:8080/#/join?game=abc')
    })
    Object.defineProperty(document, 'execCommand', { value: execSpy, configurable: true })

    const ok = await copyToClipboard('http://192.168.1.10:8080/#/join?game=abc')
    expect(ok).toBe(true)
    expect(observedParent).toBe(dialog)
    expect(dialog.querySelector('textarea')).toBeNull()
  })

  it('returns false for empty text without calling clipboard APIs', async () => {
    expect(await copyToClipboard('')).toBe(false)
  })
})

describe('Android host file export bridge', () => {
  afterEach(() => {
    delete (window as Window & { __DF_ANDROID__?: unknown }).__DF_ANDROID__
    vi.restoreAllMocks()
  })

  it('delegates downloadResponse to window.__DF_ANDROID__.saveBase64File when running inside Android shell', async () => {
    const saveBase64File = vi.fn()
    ;(window as Window & { __DF_ANDROID__?: unknown }).__DF_ANDROID__ = { saveBase64File }

    const res = new Response(new Uint8Array([80, 75, 3, 4]), {
      headers: {
        'Content-Type': 'application/zip',
        'Content-Disposition': 'attachment; filename="hs-demo.dfhandoff.zip"',
      },
    })
    const filename = await downloadResponse(res, 'fallback.zip')
    expect(filename).toBe('hs-demo.dfhandoff.zip')
    expect(saveBase64File).toHaveBeenCalledTimes(1)
    expect(saveBase64File).toHaveBeenCalledWith('hs-demo.dfhandoff.zip', 'application/zip', 'UEsDBA==')
  })

  it('delegates downloadBlob to Android host bridge when available', async () => {
    const saveBase64File = vi.fn()
    ;(window as Window & { __DF_ANDROID__?: unknown }).__DF_ANDROID__ = { saveBase64File }

    downloadBlob(new Blob(['hello'], { type: 'text/plain' }), 'note.txt')
    await vi.waitFor(() => {
      expect(saveBase64File).toHaveBeenCalledWith('note.txt', 'text/plain', 'aGVsbG8=')
    })
  })
})

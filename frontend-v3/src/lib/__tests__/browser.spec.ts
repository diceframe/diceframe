import { afterEach, describe, expect, it, vi } from 'vitest'
import { copyToClipboard } from '../browser'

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

import { describe, expect, it, vi } from 'vitest'
import { resetAssistantGeometry } from '../useAssistantShell'

describe('resetAssistantGeometry', () => {
  it('clears saved window and launcher geometry and notifies the mounted shell', () => {
    localStorage.setItem('diceframe_assistant_window', JSON.stringify({ x: -999, y: -999, width: 460, height: 660 }))
    localStorage.setItem('diceframe_assistant_launcher_position', JSON.stringify({ x: -500, y: -500 }))
    const listener = vi.fn()
    window.addEventListener('diceframe-assistant-launcher-reset', listener)

    resetAssistantGeometry()

    expect(localStorage.getItem('diceframe_assistant_window')).toBeNull()
    expect(localStorage.getItem('diceframe_assistant_launcher_position')).toBeNull()
    expect(listener).toHaveBeenCalledTimes(1)
    window.removeEventListener('diceframe-assistant-launcher-reset', listener)
  })
})

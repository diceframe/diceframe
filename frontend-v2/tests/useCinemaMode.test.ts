import { beforeEach, describe, expect, it } from 'vitest'
import { nextTick } from 'vue'
import { useCinemaMode } from '../src/features/play/cinema/useCinemaMode'

describe('useCinemaMode', () => {
  beforeEach(() => localStorage.clear())

  it('defaults to off and persists toggles across instances', async () => {
    const first = useCinemaMode()
    expect(first.enabled.value).toBe(false)
    first.toggle()
    expect(first.enabled.value).toBe(true)
    await nextTick()
    expect(localStorage.getItem('df_play_cinema_mode')).toBe('1')

    const restored = useCinemaMode()
    expect(restored.enabled.value).toBe(true)
    restored.toggle()
    expect(restored.enabled.value).toBe(false)
    await nextTick()
    expect(localStorage.getItem('df_play_cinema_mode')).toBe('0')
  })

  it('leaves reading mode before running a chrome action', () => {
    const mode = useCinemaMode()
    mode.toggle()
    let opened = false
    mode.exitAnd(() => { opened = true })
    expect(opened).toBe(true)
    expect(mode.enabled.value).toBe(false)
  })
})
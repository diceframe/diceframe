import { describe, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'
import { mount } from '@vue/test-utils'
import { useAudioPreview } from '../useAudioPreview'
import { stableRowKey } from '@/lib/stableKey'

describe('useAudioPreview', () => {
  it('pauses active audio and revokes object URLs on unmount and replay', async () => {
    const pauseSpy = vi.fn()
    const playSpy = vi.fn().mockResolvedValue(undefined)
    const revokeSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    let urlCounter = 0
    const createSpy = vi.spyOn(URL, 'createObjectURL').mockImplementation(() => `blob:test-${++urlCounter}`)

    class FakeAudio {
      src: string
      playbackRate = 1
      onended: (() => void) | null = null
      onerror: (() => void) | null = null
      constructor(src: string) { this.src = src }
      play = playSpy
      pause = pauseSpy
    }
    const origAudio = globalThis.Audio
    globalThis.Audio = FakeAudio as unknown as typeof Audio

    try {
      let api!: ReturnType<typeof useAudioPreview>
      const Host = defineComponent({
        setup() {
          api = useAudioPreview()
          return () => null
        },
      })
      const wrapper = mount(Host)
      await api.playBlob(new Blob(['a']), 1.25)
      expect(playSpy).toHaveBeenCalledTimes(1)
      expect(createSpy).toHaveBeenCalledTimes(1)

      // Replay halts first audio and revokes first URL
      await api.playBlob(new Blob(['b']), 1.0)
      expect(pauseSpy).toHaveBeenCalledTimes(1)
      expect(revokeSpy).toHaveBeenCalledWith('blob:test-1')

      // Unmount halts second audio and revokes second URL
      wrapper.unmount()
      expect(pauseSpy).toHaveBeenCalledTimes(2)
      expect(revokeSpy).toHaveBeenCalledWith('blob:test-2')
    } finally {
      globalThis.Audio = origAudio
      revokeSpy.mockRestore()
      createSpy.mockRestore()
    }
  })
})

describe('stableRowKey', () => {
  it('returns identical keys per object reference without mutating the object', () => {
    const a = { name: 'Sword' }
    const b = { name: 'Sword' }
    const ka1 = stableRowKey(a, 'item')
    const ka2 = stableRowKey(a, 'item')
    const kb = stableRowKey(b, 'item')
    expect(ka1).toBe(ka2)
    expect(ka1).not.toBe(kb)
    expect(Object.keys(a)).toEqual(['name'])
  })
})

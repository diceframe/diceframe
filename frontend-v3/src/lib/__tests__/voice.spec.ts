import { defineComponent } from 'vue'
import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { useVoiceInput } from '../voice'

function mountVoice(onTranscript = vi.fn()) {
  let api!: ReturnType<typeof useVoiceInput>
  const Host = defineComponent({
    setup() {
      api = useVoiceInput(onTranscript)
      return {}
    },
    template: '<div />',
  })
  const wrapper = mount(Host)
  return { wrapper, api }
}

describe('useVoiceInput', () => {
  it('stops acquired media tracks when MediaRecorder start throws', async () => {
    const stop = vi.fn()
    const stream = { getTracks: () => [{ stop }] } as unknown as MediaStream
    const originalMediaDevices = Object.getOwnPropertyDescriptor(navigator, 'mediaDevices')
    const originalRecorder = globalThis.MediaRecorder
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia: vi.fn().mockResolvedValue(stream) },
    })
    class ThrowingStartRecorder {
      state = 'inactive'
      start(): void { throw new Error('recorder start failed') }
      stop(): void { /* noop */ }
    }
    ;(globalThis as Record<string, unknown>).MediaRecorder = ThrowingStartRecorder

    const { wrapper, api } = mountVoice()
    try {
      await api.toggle(true)
      expect(stop).toHaveBeenCalledTimes(1)
      expect(api.recording.value).toBe(false)
      expect(api.error.value).toBe('recorder start failed')
    } finally {
      wrapper.unmount()
      ;(globalThis as Record<string, unknown>).MediaRecorder = originalRecorder
      if (originalMediaDevices) Object.defineProperty(navigator, 'mediaDevices', originalMediaDevices)
      else delete (navigator as unknown as Record<string, unknown>).mediaDevices
    }
  })

  it('stops acquired media tracks when MediaRecorder construction throws', async () => {
    const stop = vi.fn()
    const stream = { getTracks: () => [{ stop }] } as unknown as MediaStream
    const originalMediaDevices = Object.getOwnPropertyDescriptor(navigator, 'mediaDevices')
    const originalRecorder = globalThis.MediaRecorder
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia: vi.fn().mockResolvedValue(stream) },
    })
    class ThrowingConstructor {
      constructor() { throw new Error('recorder setup failed') }
    }
    ;(globalThis as Record<string, unknown>).MediaRecorder = ThrowingConstructor

    const { wrapper, api } = mountVoice()
    try {
      await api.toggle(true)
      expect(stop).toHaveBeenCalledTimes(1)
      expect(api.recording.value).toBe(false)
      expect(api.error.value).toBe('recorder setup failed')
    } finally {
      wrapper.unmount()
      ;(globalThis as Record<string, unknown>).MediaRecorder = originalRecorder
      if (originalMediaDevices) Object.defineProperty(navigator, 'mediaDevices', originalMediaDevices)
      else delete (navigator as unknown as Record<string, unknown>).mediaDevices
    }
  })
})

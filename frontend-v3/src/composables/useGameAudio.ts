import { onBeforeUnmount, ref, type Ref } from 'vue'
import { gamesApi } from '@/api/modules/games'
import { browserSpeak, stopBrowserSpeak } from '@/lib/voice'

/**
 * Manages server TTS audio playback with automatic browser speechSynthesis fallback,
 * stale-request epoch cancellation, ObjectURL revocation, and unmount cleanup.
 */
export function useGameAudio(gameKey: Ref<string>) {
  const speakingKey = ref('')
  let activeAudio: HTMLAudioElement | null = null
  let activeAudioUrl = ''
  let speakEpoch = 0

  function stopAudio() {
    stopBrowserSpeak()
    if (activeAudio) {
      activeAudio.pause()
      activeAudio = null
    }
    if (activeAudioUrl) {
      URL.revokeObjectURL(activeAudioUrl)
      activeAudioUrl = ''
    }
    speakingKey.value = ''
  }

  async function speak(key: string, text: string) {
    if (speakingKey.value === key) {
      speakEpoch += 1
      stopAudio()
      return
    }
    if (!gameKey.value || !text.trim()) return
    const epoch = ++speakEpoch
    stopAudio()
    speakingKey.value = key
    const snippet = text.slice(0, 1200)
    try {
      const res = await gamesApi.speech(gameKey.value, snippet)
      if (epoch !== speakEpoch) return
      const ct = res.headers.get('content-type') || ''
      if (ct.includes('audio')) {
        const blob = await res.blob()
        if (epoch !== speakEpoch) return
        activeAudioUrl = URL.createObjectURL(blob)
        activeAudio = new Audio(activeAudioUrl)
        activeAudio.onended = stopAudio
        activeAudio.onerror = stopAudio
        await activeAudio.play()
        return
      }
      if (!browserSpeak(snippet, stopAudio)) stopAudio()
    } catch {
      if (epoch !== speakEpoch) return
      if (!browserSpeak(snippet, stopAudio)) stopAudio()
    }
  }

  onBeforeUnmount(() => {
    speakEpoch += 1
    stopAudio()
  })

  return { speakingKey, speak, stopAudio }
}

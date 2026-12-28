import { onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { gamesApi } from '@/api/modules/games'
import type { LogEntry } from '@/api/types'
import { stripNarrativeTags } from '@/lib/ruleDisplay'
import { browserSpeak, stopBrowserSpeak } from '@/lib/voice'

const AUTO_SPEAK_KEY = 'trpg_auto_speak_gm'
const TTS_RATE_KEY = 'trpg_tts_rate'

function readAutoSpeak(): boolean {
  try {
    return localStorage.getItem(AUTO_SPEAK_KEY) === '1'
  } catch {
    return false
  }
}

function readTtsRate(): number {
  try {
    const rate = Number(localStorage.getItem(TTS_RATE_KEY))
    return Number.isFinite(rate) && rate >= 0.5 && rate <= 3 ? rate : 1.0
  } catch {
    return 1.0
  }
}

/**
 * Manages server TTS audio playback with automatic browser speechSynthesis fallback,
 * stale-request epoch cancellation, auto-speak preference, ObjectURL revocation, and unmount cleanup.
 */
export function useGameAudio(gameKey: Ref<string>, log?: Ref<LogEntry[]>) {
  const speakingKey = ref('')
  const autoSpeak = ref(readAutoSpeak())
  let activeAudio: HTMLAudioElement | null = null
  let activeAudioUrl = ''
  let speakEpoch = 0
  let lastAutoSpokenRound = 0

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

  function toggleAutoSpeak() {
    autoSpeak.value = !autoSpeak.value
    try {
      localStorage.setItem(AUTO_SPEAK_KEY, autoSpeak.value ? '1' : '0')
    } catch { /* ignore */ }
    if (!autoSpeak.value && speakingKey.value) {
      speakEpoch += 1
      stopAudio()
    }
  }

  async function speak(
    key: string,
    text: string,
    opts?: { voice?: string; language?: string; speed?: number },
  ) {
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
      const res = await gamesApi.speech(gameKey.value, snippet, opts)
      if (epoch !== speakEpoch) return
      const ct = res.headers.get('content-type') || ''
      if (ct.includes('audio')) {
        const blob = await res.blob()
        if (epoch !== speakEpoch) return
        activeAudioUrl = URL.createObjectURL(blob)
        activeAudio = new Audio(activeAudioUrl)
        activeAudio.playbackRate = readTtsRate()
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

  if (log) {
    watch(gameKey, () => { lastAutoSpokenRound = 0 })
    watch(
      () => log.value.length,
      (nextLen, prevLen) => {
        const latest = log.value[nextLen - 1]
        const rNum = Number(latest?.round ?? nextLen)
        if (!prevLen || !latest) {
          if (rNum > lastAutoSpokenRound) lastAutoSpokenRound = rNum
          return
        }
        if (nextLen > prevLen && rNum > lastAutoSpokenRound) {
          lastAutoSpokenRound = rNum
          if (autoSpeak.value) {
            const text = stripNarrativeTags(String(latest.gm_response || ''))
            if (text) void speak(`r-${rNum}`, text)
          }
        }
      },
    )
  }

  onBeforeUnmount(() => {
    speakEpoch += 1
    stopAudio()
  })

  return { speakingKey, autoSpeak, toggleAutoSpeak, speak, stopAudio }
}

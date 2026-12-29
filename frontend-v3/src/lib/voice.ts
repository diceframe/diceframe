import { onBeforeUnmount, ref } from 'vue'
import { configApi } from '@/api/endpoints'
import { getActiveLocale, i18n } from '@/lib/i18n'

function voiceText(key: string): string {
  return String(i18n.global.t(key))
}

export function readTtsRate(): number {
  try {
    const n = Number(localStorage.getItem('trpg_tts_rate'))
    return Number.isFinite(n) && n >= 0.5 && n <= 3 ? n : 1.0
  } catch {
    return 1.0
  }
}

export function browserSpeak(text: string, onEnd?: () => void): boolean {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return false
  window.speechSynthesis.cancel()
  const utter = new SpeechSynthesisUtterance(text)
  utter.rate = readTtsRate()
  if (onEnd) {
    utter.onend = onEnd
    utter.onerror = onEnd
  }
  window.speechSynthesis.speak(utter)
  return true
}

export function stopBrowserSpeak(): void {
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    window.speechSynthesis.cancel()
  }
}

export function useVoiceInput(onTranscript: (text: string) => void) {
  const recording = ref(false)
  const transcribing = ref(false)
  const seconds = ref(0)
  const error = ref('')

  let recorder: MediaRecorder | null = null
  let chunks: Blob[] = []
  let timer: number | null = null
  let recognition: { stop: () => void } | null = null
  let aborted = false

  function cleanupTimer() {
    if (timer) {
      window.clearInterval(timer)
      timer = null
    }
    seconds.value = 0
  }

  async function toggle(preferServer = false) {
    error.value = ''
    if (recording.value) {
      if (recorder && recorder.state !== 'inactive') recorder.stop()
      if (recognition) recognition.stop()
      recording.value = false
      cleanupTimer()
      return
    }

    // Try Web Speech API directly when server ASR isn't required
    const SpeechRec = !preferServer
      ? ((window as unknown as Record<string, unknown>).SpeechRecognition ||
        (window as unknown as Record<string, unknown>).webkitSpeechRecognition)
      : null

    if (typeof SpeechRec === 'function') {
      try {
        const rec = new (SpeechRec as new () => {
          lang: string
          continuous: boolean
          interimResults: boolean
          onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
          onerror: ((e: { error: string }) => void) | null
          onend: (() => void) | null
          start: () => void
          stop: () => void
        })()
        rec.lang = document.documentElement.lang || getActiveLocale()
        rec.continuous = false
        rec.interimResults = false
        rec.onresult = (e) => {
          const text = Array.from(e.results)
            .map(r => r[0]?.transcript || '')
            .join(' ')
            .trim()
          if (text) onTranscript(text)
        }
        rec.onerror = (e) => {
          error.value = e.error || voiceText('asrRecordFailed')
        }
        rec.onend = () => {
          recording.value = false
          cleanupTimer()
          recognition = null
        }
        recognition = rec
        rec.start()
        recording.value = true
        timer = window.setInterval(() => { seconds.value += 1 }, 1000)
        return
      } catch { /* fall through to MediaRecorder */ }
    }

    // Fallback: record audio Blob and transcribe via backend /api/asr/test
    let stream: MediaStream | null = null
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      chunks = []
      recorder = new MediaRecorder(stream)
      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.push(e.data)
      }
      const activeStream = stream
      recorder.onstop = async () => {
        activeStream.getTracks().forEach(tr => tr.stop())
        cleanupTimer()
        if (aborted || !chunks.length) return
        transcribing.value = true
        try {
          const mimeType = recorder?.mimeType || 'audio/webm'
          const blob = new Blob(chunks, { type: mimeType })
          const res = await configApi.asrTest(blob)
          if (aborted) return
          if (res.text) onTranscript(res.text)
          else if (res.error) error.value = res.error
        } catch (err) {
          if (!aborted) error.value = err instanceof Error ? err.message : voiceText('asrFailed')
        } finally {
          transcribing.value = false
        }
      }
      recorder.start()
      recording.value = true
      timer = window.setInterval(() => { seconds.value += 1 }, 1000)
    } catch (err) {
      stream?.getTracks().forEach(tr => tr.stop())
      recorder = null
      chunks = []
      error.value = err instanceof Error ? err.message : voiceText('asrMicDenied')
    }
  }

  onBeforeUnmount(() => {
    aborted = true
    cleanupTimer()
    if (recorder && recorder.state !== 'inactive') {
      try { recorder.stop() } catch { /* ignore */ }
    }
    if (recognition) {
      try { recognition.stop() } catch { /* ignore */ }
    }
  })

  return { recording, transcribing, seconds, error, toggle }
}

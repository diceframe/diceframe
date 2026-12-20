import { computed, onBeforeUnmount, ref } from 'vue'
import { transcribeAssistantAudio } from './api'
import { useSettingsStore } from '@/stores/useSettingsStore'

interface RecognitionResultLike {
  isFinal: boolean
  0: { transcript: string }
}

interface RecognitionEventLike {
  resultIndex: number
  results: ArrayLike<RecognitionResultLike>
}

interface RecognitionLike {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((event: RecognitionEventLike) => void) | null
  onerror: ((event: { error?: string }) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}

type RecognitionCtor = new () => RecognitionLike

function recognitionCtor(): RecognitionCtor | null {
  if (typeof window === 'undefined' || window.isSecureContext === false) return null
  const scope = window as unknown as {
    SpeechRecognition?: RecognitionCtor
    webkitSpeechRecognition?: RecognitionCtor
  }
  return scope.SpeechRecognition || scope.webkitSpeechRecognition || null
}

function asrLanguageFor(locale: string): string {
  const raw = String(locale || '').trim().toLowerCase()
  if (raw.startsWith('zh')) return 'zh-CN'
  if (raw.startsWith('ja')) return 'ja-JP'
  if (raw.startsWith('de')) return 'de-DE'
  if (raw.startsWith('ru')) return 'ru-RU'
  return 'en-US'
}

export function useAssistantVoice(onTranscript: (text: string) => void) {
  const settingsStore = useSettingsStore()

  const recording = ref(false)
  const transcribing = ref(false)
  const interim = ref('')
  const error = ref('')

  let recognition: RecognitionLike | null = null
  let recorder: MediaRecorder | null = null
  let activeStream: MediaStream | null = null
  let audioChunks: Blob[] = []
  let voiceGeneration = 0

  const serverAsrReady = computed(() => {
    const cfg = settingsStore.config
    return cfg.asr_provider === 'openai-compatible' && Boolean(String(cfg.asr_provider_ref || '').trim())
  })

  const engine = computed<'server' | 'browser' | 'none'>(() => {
    if (serverAsrReady.value) return 'server'
    return recognitionCtor() ? 'browser' : 'none'
  })

  function stopTracks() {
    activeStream?.getTracks().forEach(tr => tr.stop())
    activeStream = null
  }

  function cancel() {
    voiceGeneration += 1
    const rec = recognition
    recognition = null
    try { rec?.abort() } catch { /* ignore */ }
    if (recorder && recorder.state !== 'inactive') {
      try { recorder.stop() } catch { /* ignore */ }
    }
    recorder = null
    stopTracks()
    audioChunks = []
    recording.value = false
    transcribing.value = false
    interim.value = ''
  }

  function startBrowserRecognition(locale: string) {
    const Ctor = recognitionCtor()
    if (!Ctor) {
      error.value = 'unsupported'
      return
    }
    const generation = ++voiceGeneration
    const session = new Ctor()
    session.lang = asrLanguageFor(locale)
    session.continuous = false
    session.interimResults = true
    session.onresult = (event) => {
      let pending = ''
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const res = event.results[i]
        const text = res[0]?.transcript || ''
        if (generation !== voiceGeneration) return
        if (res.isFinal) {
          if (text.trim()) onTranscript(text.trim())
        } else {
          pending += text
        }
      }
      interim.value = pending
    }
    session.onerror = (event) => {
      if (generation !== voiceGeneration) return
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        error.value = 'mic-denied'
      } else if (event.error !== 'aborted' && event.error !== 'no-speech') {
        error.value = event.error || 'failed'
      }
    }
    session.onend = () => {
      if (generation !== voiceGeneration) return
      if (recognition === session) recognition = null
      recording.value = false
      interim.value = ''
    }
    recognition = session
    recording.value = true
    try {
      session.start()
    } catch {
      if (generation === voiceGeneration) {
        recognition = null
        recording.value = false
        error.value = 'failed'
      }
    }
  }

  async function startServerRecording(locale: string) {
    const generation = ++voiceGeneration
    recording.value = true
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (generation !== voiceGeneration || !recording.value) {
        stream.getTracks().forEach(tr => tr.stop())
        return
      }
      activeStream = stream
      audioChunks = []
      const rec = new MediaRecorder(stream)
      rec.ondataavailable = (ev) => {
        if (ev.data.size > 0) audioChunks.push(ev.data)
      }
      rec.onstop = async () => {
        stopTracks()
        if (generation !== voiceGeneration || !audioChunks.length) return
        transcribing.value = true
        try {
          const blob = new Blob(audioChunks, { type: rec.mimeType || 'audio/webm' })
          const text = await transcribeAssistantAudio(blob, asrLanguageFor(locale))
          if (generation === voiceGeneration && text) onTranscript(text)
        } catch (err) {
          if (generation === voiceGeneration) {
            error.value = err instanceof Error ? err.message : 'failed'
          }
        } finally {
          if (generation === voiceGeneration) transcribing.value = false
        }
      }
      recorder = rec
      rec.start()
    } catch (err) {
      if (generation === voiceGeneration) {
        stopTracks()
        recorder = null
        recording.value = false
        error.value = err instanceof DOMException && err.name === 'NotAllowedError'
          ? 'mic-denied'
          : (err instanceof Error ? err.message : 'failed')
      }
    }
  }

  async function toggle(locale: string) {
    error.value = ''
    if (recording.value) {
      recording.value = false
      if (recorder && recorder.state !== 'inactive') {
        recorder.stop()
        recorder = null
      } else if (recognition) {
        recognition.stop()
      } else {
        cancel()
      }
      return
    }
    if (transcribing.value) return
    if (engine.value === 'server') {
      await startServerRecording(locale)
    } else if (engine.value === 'browser') {
      startBrowserRecognition(locale)
    } else {
      error.value = 'unsupported'
    }
  }

  onBeforeUnmount(cancel)

  return {
    recording,
    transcribing,
    interim,
    error,
    engine,
    toggle,
    cancel,
  }
}

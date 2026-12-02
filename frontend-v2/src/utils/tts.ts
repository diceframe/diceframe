import { ref } from 'vue'
import { speechApi } from '@/api/speech'
import type { AppConfig } from '@/api/types'

export interface SpeakOptions {
  lang?: string
  rate?: number
  pitch?: number
  gameKey?: string
  /** Owner-only DF Agent speech: uses the configured provider without a game. */
  assistant?: boolean
  role?: 'gm' | 'player'
  voice?: string
  onEnd?: () => void
}

interface RuntimeTtsConfig {
  provider: 'browser' | 'openai-compatible' | 'gpt-sovits' | 'edge-tts' | 'local-kokoro'
  defaultVoice: string
  gmVoice: string
  playerVoice: string
}

export interface SpeakSequenceItem {
  text: string
  voice?: string
  role?: 'gm' | 'player'
}

interface ArchetypeBrowserHint {
  pitch: number
  rate: number
  tokens: string[]
}

const ARCHETYPE_BROWSER_HINTS: Record<string, ArchetypeBrowserHint> = {
  'archetype:narrator': { pitch: 0.95, rate: 0.96, tokens: ['yunyang', '云扬', 'xiaoxiao', '晓晓'] },
  'archetype:female_teen': { pitch: 1.35, rate: 1.06, tokens: ['xiaoyi', '晓伊', 'xiaoxiao', '晓晓', 'female', '女'] },
  'archetype:female_youth': { pitch: 1.18, rate: 1.0, tokens: ['xiaoxiao', '晓晓', 'xiaoyi', '晓伊', 'female', '女'] },
  'archetype:female_mature': { pitch: 1.02, rate: 0.95, tokens: ['huihui', '慧慧', 'hsiaochen', 'female', '女'] },
  'archetype:female_elder': { pitch: 0.88, rate: 0.88, tokens: ['huihui', '慧慧', 'xiaoni', 'female', '女'] },
  'archetype:male_teen': { pitch: 1.22, rate: 1.05, tokens: ['yunxia', '云夏', 'yunxi', '云希', 'male', '男'] },
  'archetype:male_youth': { pitch: 1.04, rate: 1.0, tokens: ['yunxi', '云希', 'kangkang', '康康', 'male', '男'] },
  'archetype:male_mature': { pitch: 0.85, rate: 0.95, tokens: ['yunjian', '云健', 'kangkang', '康康', 'male', '男'] },
  'archetype:male_elder': { pitch: 0.72, rate: 0.86, tokens: ['yunyang', '云扬', 'yunjian', 'male', '男'] },
  'archetype:mysterious': { pitch: 0.82, rate: 0.9, tokens: ['hiumaan', 'xiaoxiao', 'yunxi'] },
}

const CHARACTER_ARCHETYPE_POOL = [
  'archetype:female_teen',
  'archetype:female_youth',
  'archetype:female_mature',
  'archetype:female_elder',
  'archetype:male_teen',
  'archetype:male_youth',
  'archetype:male_mature',
  'archetype:male_elder',
  'archetype:mysterious',
] as const

const FEMALE_HINT_RE = /女|少女|小姐|姐姐|妹妹|母亲|阿姨|奶奶|御姐|萝莉|魔女|公主|皇后|夫人|\bfemale\b|\bwoman\b|\bgirl\b|\blady\b/i
const MALE_HINT_RE = /男|先生|少年|小伙|大叔|哥哥|弟弟|父亲|叔叔|爷爷|老头|王子|国王|\bmale\b|\bman\b|\bboy\b/i
const ELDER_HINT_RE = /老年|老人|老者|老太|老妪|爷爷|奶奶|长老|\belder\b|\bold\b|\bsenior\b/i
const TEEN_HINT_RE = /少年|少女|孩子|男孩|女孩|正太|萝莉|\bteen\b|\bchild\b|\byoung\b/i
const MATURE_HINT_RE = /中年|大叔|大婶|御姐|夫人|\bmature\b|\bmiddle\b/i

function stableHash(input: string): number {
  let hash = 2166136261
  for (let i = 0; i < input.length; i += 1) {
    hash ^= input.charCodeAt(i)
    hash = Math.imul(hash, 16777619)
  }
  return hash >>> 0
}

export function autoCastSpeakerVoice(
  speakerName: string,
  description = '',
  usedVoices: Iterable<string> = [],
): string {
  const combined = `${speakerName} ${description}`.trim()
  const gender = FEMALE_HINT_RE.test(combined) ? 'female' : MALE_HINT_RE.test(combined) ? 'male' : ''
  const age = ELDER_HINT_RE.test(combined) ? 'elder' : TEEN_HINT_RE.test(combined) ? 'teen' : MATURE_HINT_RE.test(combined) ? 'mature' : ''
  let pool: string[] = [...CHARACTER_ARCHETYPE_POOL]
  if (gender) pool = pool.filter(id => id.includes(`:${gender}_`))
  if (age) {
    const aged = pool.filter(id => id.endsWith(`_${age}`))
    if (aged.length) pool = aged
  }
  const used = new Set(usedVoices)
  const unused = pool.filter(id => !used.has(id))
  const candidates = unused.length ? unused : pool
  const normalized = speakerName.replace(/[（(][^）)]*[）)]/g, '').replace(/\s+/g, '').toLowerCase()
  return candidates[stableHash(normalized || 'npc') % candidates.length] || 'archetype:male_youth'
}

const RATE_STORAGE_KEY = 'trpg_tts_rate'
export const DEFAULT_TTS_RATE = 1.0
export const ttsRuntimeConfig = ref<RuntimeTtsConfig>({
  provider: 'browser',
  defaultVoice: 'alloy',
  gmVoice: '',
  playerVoice: '',
})

let configPromise: Promise<void> | null = null

export async function initializeTts(force = false): Promise<void> {
  if (configPromise && !force) return configPromise
  configPromise = speechApi.publicConfig().then((config: AppConfig) => {
    const provider = config.tts_provider
    ttsRuntimeConfig.value = {
      provider: (
        provider === 'openai-compatible'
        || provider === 'gpt-sovits'
        || provider === 'edge-tts'
        || provider === 'local-kokoro'
      ) ? provider : 'browser',
      defaultVoice: String(config.tts_default_voice || 'alloy'),
      gmVoice: String(config.tts_gm_voice || ''),
      playerVoice: String(config.tts_player_voice || ''),
    }
  }).catch(() => {
    ttsRuntimeConfig.value = { provider: 'browser', defaultVoice: 'alloy', gmVoice: '', playerVoice: '' }
    configPromise = null
  })
  return configPromise
}

export function ttsRate(): number {
  try {
    const raw = Number(localStorage.getItem(RATE_STORAGE_KEY))
    if (Number.isFinite(raw) && raw >= 0.5 && raw <= 5) return raw
  } catch { /* localStorage unavailable: use the default */ }
  return DEFAULT_TTS_RATE
}

export function setTtsRate(rate: number): void {
  const clamped = Math.min(5, Math.max(0.5, Number(rate) || DEFAULT_TTS_RATE))
  try { localStorage.setItem(RATE_STORAGE_KEY, String(clamped)) } catch { /* ignore */ }
}

let voices: SpeechSynthesisVoice[] = []

function browserSupported(): boolean {
  return typeof window !== 'undefined' && 'speechSynthesis' in window
}

function loadVoices(): void {
  if (!browserSupported()) return
  voices = window.speechSynthesis.getVoices()
}

if (typeof window !== 'undefined') {
  loadVoices()
  if (browserSupported()) {
    window.speechSynthesis.addEventListener('voiceschanged', loadVoices)
  }
}

export function ttsSupported(): boolean {
  return browserSupported() || ttsRuntimeConfig.value.provider !== 'browser'
}

function pickVoice(lang: string, voiceHint = ''): SpeechSynthesisVoice | null {
  const normalized = lang.toLowerCase()
  const langMatched = voices.filter(voice => voice.lang.toLowerCase().replace('_', '-').startsWith(normalized.split('-')[0] || normalized))
  const candidates = langMatched.length ? langMatched : voices
  const archetypeHint = ARCHETYPE_BROWSER_HINTS[voiceHint]
  if (archetypeHint) {
    for (const token of archetypeHint.tokens) {
      const hit = candidates.find(voice => voice.name.toLowerCase().includes(token.toLowerCase()))
      if (hit) return hit
    }
  }
  return voices.find(voice => voice.lang.toLowerCase().replace('_', '-').startsWith(normalized)) || candidates[0] || null
}

export const speakingKey = ref<string>('')

export function stripHtml(text: string): string {
  const raw = String(text || '')
  if (!raw.includes('<') && !raw.includes('&')) return raw
  return raw
    .replace(/<[^>]+>/g, '')
    .replace(/&quot;/g, '"')
    .replace(/&#39;|&apos;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .trim()
}

export function chunkSpeechText(text: string, maxChars = 1200): string[] {
  const plain = stripHtml(text).replace(/\s+/g, ' ').trim()
  if (!plain) return []
  const bounded = Math.max(200, Math.min(maxChars, 2000))
  const sentences = plain
    .replace(/([。！？.!?；;])/g, '$1\u0000')
    .split('\u0000')
    .map(part => part.trim())
    .filter(Boolean)
  const chunks: string[] = []
  let current = ''
  for (const sentence of sentences) {
    if (sentence.length > bounded) {
      if (current) chunks.push(current)
      for (let offset = 0; offset < sentence.length; offset += bounded) {
        chunks.push(sentence.slice(offset, offset + bounded))
      }
      current = ''
    } else if (!current || current.length + sentence.length + 1 <= bounded) {
      current = current ? `${current} ${sentence}` : sentence
    } else {
      chunks.push(current)
      current = sentence
    }
  }
  if (current) chunks.push(current)
  return chunks
}

let currentAudio: HTMLAudioElement | null = null
let currentAudioUrl = ''
let settleAudioPlayback: (() => void) | null = null
let playbackGeneration = 0

function cleanupAudio(): void {
  if (currentAudio) {
    currentAudio.onended = null
    currentAudio.onerror = null
    currentAudio.pause()
    currentAudio = null
  }
  if (currentAudioUrl) {
    URL.revokeObjectURL(currentAudioUrl)
    currentAudioUrl = ''
  }
  const settle = settleAudioPlayback
  settleAudioPlayback = null
  settle?.()
}

function voiceFor(options: SpeakOptions): string {
  if (options.voice) return options.voice
  if (options.role === 'gm' && ttsRuntimeConfig.value.gmVoice) return ttsRuntimeConfig.value.gmVoice
  if (options.role === 'player' && ttsRuntimeConfig.value.playerVoice) return ttsRuntimeConfig.value.playerVoice
  return ttsRuntimeConfig.value.defaultVoice
}

function speakInBrowser(text: string, key: string, options: SpeakOptions): void {
  if (!browserSupported()) {
    if (speakingKey.value === key) speakingKey.value = ''
    options.onEnd?.()
    return
  }
  const synth = window.speechSynthesis
  synth.cancel()
  speakingKey.value = key
  const utterance = new SpeechSynthesisUtterance(stripHtml(text))
  const targetVoice = voiceFor(options)
  const archetypeHint = ARCHETYPE_BROWSER_HINTS[targetVoice]
  const voice = pickVoice(options.lang || 'zh-CN', targetVoice)
  if (voice) utterance.voice = voice
  utterance.lang = voice?.lang || options.lang || 'zh-CN'
  utterance.rate = Math.min(5, Math.max(0.5, (options.rate ?? ttsRate()) * (archetypeHint?.rate ?? 1)))
  utterance.pitch = Math.min(2, Math.max(0.5, options.pitch ?? archetypeHint?.pitch ?? 1))
  utterance.onend = () => finishSpeaking(key, options)
  utterance.onerror = () => finishSpeaking(key, options)
  synth.speak(utterance)
}

let settleBrowserPlayback: (() => void) | null = null

function speakInBrowserOnce(text: string, options: SpeakOptions, generation: number): Promise<void> {
  return new Promise(resolve => {
    if (!browserSupported() || generation !== playbackGeneration) {
      resolve()
      return
    }
    let settled = false
    const done = () => {
      if (settled) return
      settled = true
      if (settleBrowserPlayback === done) settleBrowserPlayback = null
      resolve()
    }
    const prev = settleBrowserPlayback
    settleBrowserPlayback = done
    prev?.()
    const synth = window.speechSynthesis
    synth.cancel()
    const utterance = new SpeechSynthesisUtterance(stripHtml(text))
    const targetVoice = voiceFor(options)
    const archetypeHint = ARCHETYPE_BROWSER_HINTS[targetVoice]
    const voice = pickVoice(options.lang || 'zh-CN', targetVoice)
    if (voice) utterance.voice = voice
    utterance.lang = voice?.lang || options.lang || 'zh-CN'
    utterance.rate = Math.min(5, Math.max(0.5, (options.rate ?? ttsRate()) * (archetypeHint?.rate ?? 1)))
    utterance.pitch = Math.min(2, Math.max(0.5, options.pitch ?? archetypeHint?.pitch ?? 1))
    utterance.onend = done
    utterance.onerror = done
    synth.speak(utterance)
  })
}

function finishSpeaking(key: string, options: SpeakOptions): void {
  if (speakingKey.value === key) speakingKey.value = ''
  options.onEnd?.()
}

async function playBlob(blob: Blob, generation: number): Promise<void> {
  if (generation !== playbackGeneration) return
  cleanupAudio()
  currentAudioUrl = URL.createObjectURL(blob)
  const audio = new Audio(currentAudioUrl)
  currentAudio = audio
  const ended = new Promise<void>((resolve, reject) => {
    settleAudioPlayback = resolve
    audio.onended = () => resolve()
    audio.onerror = () => reject(new Error('audio-playback-failed'))
  })
  await audio.play()
  await ended
  if (currentAudio === audio) cleanupAudio()
}

async function speakWithServer(text: string, key: string, options: SpeakOptions, generation: number): Promise<void> {
  const chunks = chunkSpeechText(text)
  let played = 0
  try {
    for (const chunk of chunks) {
      if (generation !== playbackGeneration || speakingKey.value !== key) return
      const request = {
        text: chunk,
        voice: voiceFor(options),
        language: options.lang || 'zh-CN',
        speed: options.rate ?? ttsRate(),
      }
      const blob = options.gameKey
        ? await speechApi.synthesize(options.gameKey, request)
        : await speechApi.assistantSynthesize(request)
      if (generation !== playbackGeneration || speakingKey.value !== key) return
      await playBlob(blob, generation)
      played += 1
    }
    if (generation === playbackGeneration) finishSpeaking(key, options)
  } catch {
    cleanupAudio()
    if (generation !== playbackGeneration) return
    if (played === 0 && browserSupported()) {
      speakInBrowser(text, key, options)
    } else {
      finishSpeaking(key, options)
    }
  }
}

export function ttsSpeak(text: string, key: string, options: SpeakOptions = {}): void {
  if (!text.trim() || !ttsSupported()) return
  ttsStop()
  speakingKey.value = key
  const generation = playbackGeneration
  const useServer = ttsRuntimeConfig.value.provider !== 'browser' && Boolean(options.gameKey || options.assistant)
  if (useServer) {
    void speakWithServer(text, key, options, generation)
  } else {
    speakInBrowser(text, key, options)
  }
}

export function ttsStop(): void {
  playbackGeneration += 1
  cleanupAudio()
  const settleBrowser = settleBrowserPlayback
  settleBrowserPlayback = null
  settleBrowser?.()
  if (browserSupported()) window.speechSynthesis.cancel()
  speakingKey.value = ''
}

export function ttsToggle(text: string, key: string, options: SpeakOptions = {}): void {
  if (speakingKey.value === key) ttsStop()
  else ttsSpeak(text, key, options)
}

interface SequenceChunk {
  text: string
  options: SpeakOptions
}

async function speakSequenceWithServer(
  chunks: SequenceChunk[],
  key: string,
  baseOptions: SpeakOptions,
  generation: number,
): Promise<void> {
  const fetchChunk = (chunk: SequenceChunk): Promise<Blob> => {
    const req = {
      text: chunk.text,
      voice: voiceFor(chunk.options),
      language: chunk.options.lang || 'zh-CN',
      speed: chunk.options.rate ?? ttsRate(),
    }
    return chunk.options.gameKey
      ? speechApi.synthesize(chunk.options.gameKey, req)
      : speechApi.assistantSynthesize(req)
  }
  let nextPromise: Promise<Blob> | null = chunks.length
    ? fetchChunk(chunks[0]!).catch(() => new Blob())
    : null
  try {
    for (let index = 0; index < chunks.length; index += 1) {
      if (generation !== playbackGeneration || speakingKey.value !== key) return
      const currentPromise = nextPromise || fetchChunk(chunks[index]!)
      // Prefetch the following speaker chunk while the current audio plays.
      nextPromise = index + 1 < chunks.length
        ? fetchChunk(chunks[index + 1]!).catch(() => new Blob())
        : null
      const blob = await currentPromise
      if (generation !== playbackGeneration || speakingKey.value !== key) return
      if (blob.size > 0) {
        await playBlob(blob, generation)
      } else if (browserSupported()) {
        await speakInBrowserOnce(chunks[index]!.text, chunks[index]!.options, generation)
      }
    }
    if (generation === playbackGeneration) finishSpeaking(key, baseOptions)
  } catch {
    cleanupAudio()
    if (generation !== playbackGeneration) return
    finishSpeaking(key, baseOptions)
  }
}

async function speakSequenceInBrowser(
  chunks: SequenceChunk[],
  key: string,
  baseOptions: SpeakOptions,
  generation: number,
): Promise<void> {
  for (const chunk of chunks) {
    if (generation !== playbackGeneration || speakingKey.value !== key) return
    await speakInBrowserOnce(chunk.text, chunk.options, generation)
  }
  if (generation === playbackGeneration) finishSpeaking(key, baseOptions)
}

export function ttsSpeakSequence(
  items: SpeakSequenceItem[],
  key: string,
  options: SpeakOptions = {},
): void {
  if (!ttsSupported()) return
  const chunks: SequenceChunk[] = []
  for (const item of items) {
    const itemOptions: SpeakOptions = {
      ...options,
      role: item.role ?? options.role,
      voice: item.voice || options.voice,
    }
    for (const part of chunkSpeechText(item.text)) {
      chunks.push({ text: part, options: itemOptions })
    }
  }
  if (!chunks.length) return
  ttsStop()
  speakingKey.value = key
  const generation = playbackGeneration
  const useServer = ttsRuntimeConfig.value.provider !== 'browser' && Boolean(options.gameKey || options.assistant)
  if (useServer) {
    void speakSequenceWithServer(chunks, key, options, generation)
  } else {
    void speakSequenceInBrowser(chunks, key, options, generation)
  }
}

export function ttsToggleSequence(
  items: SpeakSequenceItem[],
  key: string,
  options: SpeakOptions = {},
): void {
  if (speakingKey.value === key) ttsStop()
  else ttsSpeakSequence(items, key, options)
}

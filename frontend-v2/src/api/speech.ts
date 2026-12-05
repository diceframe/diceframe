import { api, apiBlob } from '@/api/client'
import type {
  AppConfig,
  TtsPersonalVoiceProfile,
  TtsPersonalVoiceProfileInput,
  TtsPersonalVoiceProfilesResponse,
  TtsSpeechRequest,
  TtsVoiceCatalog,
} from '@/api/types'

export const MAX_TTS_REFERENCE_BYTES = 10 * 1024 * 1024

export interface LocalTtsModelStatus {
  model_id: string
  label: string
  license: string
  installed: boolean
  ready: boolean
  runtime_available: boolean
  runtime_detail: string
  runtime_install_hint: string
  runtime_state?: 'missing' | 'installing' | 'ready' | 'unusable' | 'restart_required' | 'failed'
  runtime_version?: string
  runtime_origin?: string
  runtime_installable?: boolean
  runtime_error?: string
  approx_bytes: number
  installed_bytes: number
  installed_at: string
  source: string
  missing: string[]
  size_mismatch: string[]
  speakers: number
  sample_rate: number
  installing: boolean
  phase: string
  progress: number
  error: string
}

async function referenceFilePayload(file: File): Promise<{ file_data: string; file_name: string }> {
  if (file.size > MAX_TTS_REFERENCE_BYTES) throw new Error('tts-reference-too-large')
  if (file.type && !['audio/wav', 'audio/x-wav', 'audio/wave'].includes(file.type)) {
    throw new Error('tts-reference-invalid')
  }
  if (!file.name.toLowerCase().endsWith('.wav')) throw new Error('tts-reference-invalid')
  const bytes = new Uint8Array(await file.arrayBuffer())
  let binary = ''
  const chunkSize = 0x8000
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize))
  }
  return { file_data: btoa(binary), file_name: file.name }
}

export const speechApi = {
  publicConfig: () => api<AppConfig>('/config'),
  voices: () => api<TtsVoiceCatalog>('/tts/voices'),
  refreshVoices: () => api<TtsVoiceCatalog & { fetched_count?: number }>('/tts/voices/refresh', { method: 'POST', body: '{}' }),
  localStatus: () => api<{ ok: boolean; model: LocalTtsModelStatus }>('/tts/local/status'),
  installLocalModel: () => api<{ ok: boolean; model: LocalTtsModelStatus }>('/tts/local/install', { method: 'POST', body: '{}' }),
  installLocalArchive: (file: File) => {
    const body = new FormData()
    body.append('file', file)
    return api<{ ok: boolean; model: LocalTtsModelStatus }>('/tts/local/install-archive', { method: 'POST', body })
  },
  installLocalRuntime: () => api<{ ok: boolean; model: LocalTtsModelStatus }>('/tts/local/runtime/install', { method: 'POST', body: '{}' }),
  uninstallLocalModel: () => api<{ ok: boolean; model: LocalTtsModelStatus }>('/tts/local/model', { method: 'DELETE' }),
  profiles: () => api<TtsPersonalVoiceProfilesResponse>('/tts/profiles'),
  saveProfile: async (
    profile: TtsPersonalVoiceProfileInput,
    profileId = '',
    referenceFile?: File | null,
  ): Promise<TtsPersonalVoiceProfile> => {
    const upload = referenceFile ? await referenceFilePayload(referenceFile) : {}
    const result = await api<{ ok: boolean; profile: TtsPersonalVoiceProfile }>(
      profileId ? `/tts/profiles/${encodeURIComponent(profileId)}` : '/tts/profiles',
      {
        method: profileId ? 'PUT' : 'POST',
        body: JSON.stringify({ ...profile, ...upload }),
      },
    )
    return result.profile
  },
  deleteProfile: (profileId: string) => api<{ ok: boolean }>(
    `/tts/profiles/${encodeURIComponent(profileId)}`,
    { method: 'DELETE' },
  ),
  synthesize: async (gameKey: string, request: TtsSpeechRequest): Promise<Blob> => {
    const response = await apiBlob(`/games/${encodeURIComponent(gameKey)}/speech`, {
      method: 'POST',
      body: JSON.stringify(request),
    })
    return response.blob()
  },
  test: async (request: TtsSpeechRequest): Promise<Blob> => {
    const response = await apiBlob('/tts/test', {
      method: 'POST',
      body: JSON.stringify(request),
    })
    return response.blob()
  },
  preview: async (request: { voice?: string; language?: string; speed?: number }): Promise<Blob> => {
    const response = await apiBlob('/tts/preview', {
      method: 'POST',
      body: JSON.stringify(request),
    })
    return response.blob()
  },
  transcribe: async (gameKey: string, blob: Blob, lang = ''): Promise<string> => {
    const query = lang ? `?lang=${encodeURIComponent(lang)}` : ''
    const result = await api<{ ok: boolean; text: string }>(
      `/games/${encodeURIComponent(gameKey)}/transcription${query}`,
      { method: 'POST', body: blob },
    )
    return result.text
  },
  assistantSynthesize: async (request: TtsSpeechRequest): Promise<Blob> => {
    const response = await apiBlob('/assistant/speech', {
      method: 'POST',
      body: JSON.stringify(request),
    })
    return response.blob()
  },
  assistantTranscribe: async (blob: Blob, lang = ''): Promise<string> => {
    const query = lang ? `?lang=${encodeURIComponent(lang)}` : ''
    const result = await api<{ ok: boolean; text: string }>(
      `/assistant/transcription${query}`,
      { method: 'POST', body: blob },
    )
    return result.text
  },
  transcribeTest: async (blob: Blob, lang = ''): Promise<string> => {
    const query = lang ? `?lang=${encodeURIComponent(lang)}` : ''
    const result = await api<{ ok: boolean; text: string }>(
      `/asr/test${query}`,
      { method: 'POST', body: blob },
    )
    return result.text
  },
}

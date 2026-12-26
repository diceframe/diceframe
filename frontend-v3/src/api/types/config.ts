export interface AiProvider {
  id: string
  name: string
  base_url: string
  api_format: 'openai' | 'anthropic' | string
  models: string[]
  model_capabilities?: Record<string, string>
  configured?: boolean
  masked?: string
}

export interface SecretStatus {
  configured?: boolean
  masked?: string
}

export interface AppConfig {
  ai_providers?: AiProvider[]
  llm_provider_ref?: string
  model?: string
  model_reasoning_effort?: string
  fallback1_enabled?: boolean
  fallback1_provider_ref?: string
  fallback1_model?: string
  fallback1_reasoning_effort?: string
  fallback2_enabled?: boolean
  fallback2_provider_ref?: string
  fallback2_model?: string
  fallback2_reasoning_effort?: string
  check_model_enabled?: boolean
  check_provider_ref?: string
  check_model?: string
  check_model_reasoning_effort?: string
  embedding_enabled?: boolean
  embedding_source?: 'external' | 'local' | string
  embedding_provider_ref?: string
  embedding_model?: string
  embedding_custom_mirror_url?: string
  embedding_local_model_id?: string
  embedding_max_input?: number
  embedding_model_catalog?: Array<Record<string, unknown>>
  embedding_config_revision?: string
  imagegen_enabled?: boolean
  imagegen_provider_ref?: string
  imagegen_model?: string
  imagegen_auto_scene?: boolean
  imagegen_manual_scene?: boolean
  imagegen_auto_storyboard?: boolean
  imagegen_style_prefix?: string
  imagegen_quality?: string
  imagegen_square_size?: string
  imagegen_landscape_size?: string
  imagegen_timeout_seconds?: number
  tts_provider?: string
  tts_provider_ref?: string
  tts_model?: string
  tts_audio_format?: string
  tts_cache_mb?: number
  tts_default_voice?: string; tts_gm_voice?: string; tts_player_voice?: string; kokoro_custom_mirror_url?: string
  asr_provider?: string
  asr_provider_ref?: string
  asr_model?: string
  asr_timeout_seconds?: number
  llm_generation_options?: {
    temperature?: number | null
    top_p?: number | null
    frequency_penalty?: number | null
    presence_penalty?: number | null
  }
  context_recent_rounds?: number
  model_request_timeout_seconds?: number
  narrative_max_tokens?: number
  character_gen_max_tokens?: number
  summary_max_tokens?: number
  brief_max_tokens?: number
  analysis_max_tokens?: number
  text_gen_max_tokens?: number
  proxy_enabled?: boolean
  proxy_url?: string
  proxy_source?: string
  proxy_supported?: boolean
  public_base_url?: string
  web_cors_origins?: string
  web_cors_origins_source?: string
  bot_token?: SecretStatus
  bot_token_source?: string
  access_password?: SecretStatus
  update_channel?: string
  auto_update_enabled?: boolean
  test_timeout_seconds?: number
  assistant_agent_max_tokens?: number
  assistant_agent_task_max_tokens?: number
  game_defaults?: Record<string, unknown>
  [key: string]: unknown
}

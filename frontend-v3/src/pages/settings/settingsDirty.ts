import type { AiProvider, AppConfig } from '@/api/types'

export interface SettingsPaneHandle {
  isDirty: boolean
  saving: boolean
  save: () => Promise<boolean>
  discard: () => void
}

function normStr(val: unknown): string {
  return String(val ?? '')
}

function normOptNum(val: unknown): number | null {
  if (val === '' || val === null || val === undefined) return null
  const n = Number(val)
  return Number.isFinite(n) ? n : null
}

function normGenOpts(opts: AppConfig['llm_generation_options']) {
  return {
    temperature: normOptNum(opts?.temperature),
    top_p: normOptNum(opts?.top_p),
    frequency_penalty: normOptNum(opts?.frequency_penalty),
    presence_penalty: normOptNum(opts?.presence_penalty),
  }
}

export function normalizeProvidersForCompare(list?: AiProvider[]) {
  return (list || []).map(p => ({
    id: normStr(p.id),
    name: normStr(p.name).trim(),
    base_url: normStr(p.base_url).trim(),
    api_format: normStr(p.api_format || 'openai'),
    models: [...(p.models || [])],
    model_capabilities: Object.fromEntries(
      Object.entries(p.model_capabilities || {})
        .filter(([, cap]) => Boolean(cap) && cap !== 'auto')
        .sort(([a], [b]) => a.localeCompare(b)),
    ),
  }))
}

export function isProvidersDirty(
  drafts: AiProvider[],
  saved: AiProvider[] | undefined,
  secrets: Record<string, string>,
): boolean {
  if (Object.values(secrets || {}).some(v => String(v || '').trim().length > 0)) {
    return true
  }
  return JSON.stringify(normalizeProvidersForCompare(drafts))
    !== JSON.stringify(normalizeProvidersForCompare(saved))
}

function modelsSnapshot(c: AppConfig) {
  return {
    llm_provider_ref: normStr(c.llm_provider_ref),
    model: normStr(c.model),
    model_reasoning_effort: normStr(c.model_reasoning_effort),
    fallback1_enabled: Boolean(c.fallback1_enabled),
    fallback1_provider_ref: normStr(c.fallback1_provider_ref),
    fallback1_model: normStr(c.fallback1_model),
    fallback1_reasoning_effort: normStr(c.fallback1_reasoning_effort),
    fallback2_enabled: Boolean(c.fallback2_enabled),
    fallback2_provider_ref: normStr(c.fallback2_provider_ref),
    fallback2_model: normStr(c.fallback2_model),
    fallback2_reasoning_effort: normStr(c.fallback2_reasoning_effort),
    check_model_enabled: Boolean(c.check_model_enabled),
    check_provider_ref: normStr(c.check_provider_ref),
    check_model: normStr(c.check_model),
    check_model_reasoning_effort: normStr(c.check_model_reasoning_effort),
    embedding_enabled: Boolean(c.embedding_enabled),
    embedding_source: normStr(c.embedding_source || 'external'),
    embedding_provider_ref: normStr(c.embedding_provider_ref),
    embedding_model: normStr(c.embedding_model),
    embedding_custom_mirror_url: normStr(c.embedding_custom_mirror_url).trim(),
    embedding_max_input: normOptNum(c.embedding_max_input),
    imagegen_enabled: Boolean(c.imagegen_enabled),
    imagegen_provider_ref: normStr(c.imagegen_provider_ref),
    imagegen_model: normStr(c.imagegen_model),
    imagegen_auto_scene: Boolean(c.imagegen_auto_scene),
    imagegen_manual_scene: Boolean(c.imagegen_manual_scene),
    imagegen_auto_storyboard: Boolean(c.imagegen_auto_storyboard),
    imagegen_auto_use_manual_prompt: Boolean(c.imagegen_auto_use_manual_prompt),
    imagegen_style_prefix: normStr(c.imagegen_style_prefix),
    imagegen_manual_rules: normStr(c.imagegen_manual_rules),
    imagegen_manual_prompt: normStr(c.imagegen_manual_prompt),
    imagegen_auto_rules: normStr(c.imagegen_auto_rules),
    imagegen_auto_prompt: normStr(c.imagegen_auto_prompt),
    imagegen_square_size: normStr(c.imagegen_square_size),
    imagegen_landscape_size: normStr(c.imagegen_landscape_size),
    imagegen_quality: normStr(c.imagegen_quality),
    imagegen_timeout_seconds: normOptNum(c.imagegen_timeout_seconds),
    tts_provider: normStr(c.tts_provider || 'browser'),
    tts_provider_ref: normStr(c.tts_provider_ref),
    tts_model: normStr(c.tts_model),
    kokoro_custom_mirror_url: normStr(c.kokoro_custom_mirror_url).trim(),
    asr_provider: normStr(c.asr_provider || 'disabled'),
    asr_provider_ref: normStr(c.asr_provider_ref),
    asr_model: normStr(c.asr_model),
    llm_generation_options: normGenOpts(c.llm_generation_options),
    context_recent_rounds: normOptNum(c.context_recent_rounds),
    model_request_timeout_seconds: normOptNum(c.model_request_timeout_seconds),
    narrative_max_tokens: normOptNum(c.narrative_max_tokens),
    character_gen_max_tokens: normOptNum(c.character_gen_max_tokens),
    summary_max_tokens: normOptNum(c.summary_max_tokens),
    brief_max_tokens: normOptNum(c.brief_max_tokens),
    analysis_max_tokens: normOptNum(c.analysis_max_tokens),
    text_gen_max_tokens: normOptNum(c.text_gen_max_tokens),
  }
}

export function isModelsSectionDirty(current: AppConfig, saved: AppConfig): boolean {
  return JSON.stringify(modelsSnapshot(current)) !== JSON.stringify(modelsSnapshot(saved))
}

function normGmStyle(raw: unknown) {
  if (!raw || typeof raw !== 'object') return null
  const r = raw as Record<string, unknown>
  return {
    tone: normStr(r.tone),
    verbosity: normStr(r.verbosity ?? 'normal') || 'normal',
    pace: normStr(r.pace ?? 'normal') || 'normal',
    custom_instructions: normStr(r.custom_instructions),
  }
}

function gameSnapshot(c: AppConfig) {
  const gd = c.game_defaults || {}
  return {
    narrative_perspective: normStr(gd.narrative_perspective ?? 'auto'),
    story_mode: normStr(gd.story_mode ?? 'prose'),
    dice_reveal_mode: normStr(gd.dice_reveal_mode ?? 'auto'),
    advancement_mode: normStr(gd.advancement_mode ?? 'milestone'),
    quick_actions_enabled: Boolean(gd.quick_actions_enabled ?? true),
    push_enabled: Boolean(gd.push_enabled ?? true),
    push_quick_confirm: Boolean(gd.push_quick_confirm ?? true),
    gm_style_override: normGmStyle(gd.gm_style_override),
    assistant_agent_max_tokens: Number(c.assistant_agent_max_tokens ?? 0) || 0,
    assistant_agent_task_max_tokens: Number(c.assistant_agent_task_max_tokens ?? 256000) || 0,
  }
}

export function isGameSectionDirty(current: AppConfig, saved: AppConfig): boolean {
  return JSON.stringify(gameSnapshot(current)) !== JSON.stringify(gameSnapshot(saved))
}

export function isVoiceSectionDirty(current: AppConfig, saved: AppConfig): boolean {
  return normStr(current.tts_default_voice) !== normStr(saved.tts_default_voice)
    || normStr(current.tts_gm_voice) !== normStr(saved.tts_gm_voice)
    || normStr(current.tts_player_voice) !== normStr(saved.tts_player_voice)
}

export function isNetworkSectionDirty(
  current: AppConfig,
  saved: AppConfig,
  drafts: { proxyUrl: string; mirrorName: string; mirrorRaw: string; mirrorClone: string },
): boolean {
  if (Boolean(current.proxy_enabled) !== Boolean(saved.proxy_enabled)) return true
  return Boolean(
    drafts.proxyUrl.trim()
    || drafts.mirrorName.trim()
    || drafts.mirrorRaw.trim()
    || drafts.mirrorClone.trim(),
  )
}

export function isSharingSectionDirty(current: AppConfig, saved: AppConfig): boolean {
  if (normStr(current.public_base_url) !== normStr(saved.public_base_url)) return true
  if (current.web_cors_origins_source !== 'env' && normStr(current.web_cors_origins) !== normStr(saved.web_cors_origins)) {
    return true
  }
  return false
}

export function isSecuritySectionDirty(drafts: { newPass: string; confirmPass: string }): boolean {
  return Boolean(drafts.newPass.length > 0 || drafts.confirmPass.length > 0)
}

export function isAboutSectionDirty(current: AppConfig, saved: AppConfig): boolean {
  return normStr(current.update_channel || 'stable') !== normStr(saved.update_channel || 'stable')
    || (Number(current.test_timeout_seconds ?? 15) || 15) !== (Number(saved.test_timeout_seconds ?? 15) || 15)
}

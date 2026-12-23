import type { AiProvider, AppConfig } from '@/api/types'

export type ModelCapability = 'chat' | 'image' | 'embedding' | 'tts' | 'asr'

export const MODEL_CAPABILITIES: readonly ModelCapability[] = [
  'chat',
  'image',
  'embedding',
  'tts',
  'asr',
]

export function modelCapability(model: string, override?: string): ModelCapability {
  if (override && MODEL_CAPABILITIES.includes(override as ModelCapability)) {
    return override as ModelCapability
  }
  const value = String(model || '').toLowerCase()
  if (/(image|dall-e|flux|stable[-_. ]?diffusion|(^|[-_.])sd3|kolors|qwen[-_. ]?image|ideogram|imagen)/.test(value)) {
    return 'image'
  }
  if (/(embed|embedding|bge|e5-|text2vec|rerank)/.test(value)) return 'embedding'
  if (/(whisper|sensevoice|paraformer|funasr|speech[-_. ]?to[-_. ]?text|transcri|(^|[-_.])asr)/.test(value)) return 'asr'
  if (/(tts|cosyvoice|fish[-_. ]?speech|gpt[-_. ]?sovits|chattts|voice)/.test(value)) return 'tts'
  return 'chat'
}

export function isReasoningModel(model: string): boolean {
  return /(reason|thinking|deepseek-r|(^|[-_.])r1|(^|[-_.])o[134])/.test(String(model || '').toLowerCase())
}

export function filterModelsByCapability(
  provider: Pick<AiProvider, 'models' | 'model_capabilities'> | undefined | null,
  capability?: ModelCapability,
): string[] {
  const models = provider?.models || []
  if (!capability) return [...models]
  return models.filter(m => modelCapability(m, provider?.model_capabilities?.[m]) === capability)
}

export function providerTestTarget(
  provider: Pick<AiProvider, 'models' | 'model_capabilities'> | undefined | null,
  preferred: string,
): { model: string; imageOnly: boolean } {
  const chat = filterModelsByCapability(provider, 'chat')
  const model = chat.includes(preferred) ? preferred : chat[0] || ''
  return { model, imageOnly: !model && filterModelsByCapability(provider, 'image').length > 0 }
}

export interface ProviderDependencyRef {
  configKey: keyof AppConfig
  roleLabelKey: string
  modelKey?: keyof AppConfig
}

export const PROVIDER_DEPENDENCY_REFS: readonly ProviderDependencyRef[] = [
  { configKey: 'llm_provider_ref', roleLabelKey: 'modelRoleMain', modelKey: 'model' },
  { configKey: 'fallback1_provider_ref', roleLabelKey: 'fallbackSlot1', modelKey: 'fallback1_model' },
  { configKey: 'fallback2_provider_ref', roleLabelKey: 'fallbackSlot2', modelKey: 'fallback2_model' },
  { configKey: 'check_provider_ref', roleLabelKey: 'modelRoleCheck', modelKey: 'check_model' },
  { configKey: 'embedding_provider_ref', roleLabelKey: 'modelRoleEmbedding', modelKey: 'embedding_model' },
  { configKey: 'imagegen_provider_ref', roleLabelKey: 'modelRoleImagegen', modelKey: 'imagegen_model' },
  { configKey: 'tts_provider_ref', roleLabelKey: 'modelRoleTts', modelKey: 'tts_model' },
  { configKey: 'asr_provider_ref', roleLabelKey: 'modelRoleAsr', modelKey: 'asr_model' },
]

export function findProviderDependencies(
  config: Partial<AppConfig>,
  providerId: string,
): ProviderDependencyRef[] {
  if (!providerId) return []
  return PROVIDER_DEPENDENCY_REFS.filter(ref => String(config[ref.configKey] || '') === providerId)
}

export function groupModelsByVendor(
  models: string[],
  fallbackGroupName: string,
): Array<{ name: string; models: string[] }> {
  const groups = new Map<string, string[]>()
  for (const model of models) {
    const slash = model.indexOf('/')
    const name = slash > 0 ? model.slice(0, slash) : fallbackGroupName
    const bucket = groups.get(name) || []
    bucket.push(model)
    groups.set(name, bucket)
  }
  return [...groups.entries()].map(([name, items]) => ({ name, models: items }))
}

export interface ProviderPreset {
  id: string
  name: string
  baseUrl: string
  format: 'openai' | 'anthropic'
  defaultModel?: string
  consoleUrl?: string
  local?: boolean
  custom?: boolean
}

export const CLOUD_PROVIDER_PRESETS: ProviderPreset[] = [
  { id: 'deepseek', name: 'DeepSeek', baseUrl: 'https://api.deepseek.com/v1', format: 'openai', defaultModel: 'deepseek-chat', consoleUrl: 'https://platform.deepseek.com/api_keys' },
  { id: 'siliconflow', name: 'SiliconFlow', baseUrl: 'https://api.siliconflow.cn/v1', format: 'openai', defaultModel: 'deepseek-ai/DeepSeek-V3', consoleUrl: 'https://cloud.siliconflow.cn/account/ak' },
  { id: 'zhipu', name: 'Zhipu AI', baseUrl: 'https://open.bigmodel.cn/api/paas/v4', format: 'openai', defaultModel: 'glm-4-flash', consoleUrl: 'https://open.bigmodel.cn/usercenter/apikeys' },
  { id: 'openai', name: 'OpenAI', baseUrl: 'https://api.openai.com/v1', format: 'openai', defaultModel: 'gpt-4o-mini', consoleUrl: 'https://platform.openai.com/api-keys' },
  { id: 'anthropic', name: 'Anthropic', baseUrl: 'https://api.anthropic.com', format: 'anthropic', defaultModel: 'claude-sonnet-4-20250514', consoleUrl: 'https://console.anthropic.com/settings/keys' },
  { id: 'gemini', name: 'Google Gemini', baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai', format: 'openai', defaultModel: 'gemini-2.5-flash', consoleUrl: 'https://aistudio.google.com/apikey' },
  { id: 'custom-cloud', name: 'Custom Cloud', baseUrl: '', format: 'openai', custom: true },
]

export const LOCAL_PROVIDER_PRESETS: ProviderPreset[] = [
  { id: 'ollama', name: 'Ollama', baseUrl: 'http://127.0.0.1:11434/v1', format: 'openai', defaultModel: 'llama3.1', local: true },
  { id: 'lmstudio', name: 'LM Studio', baseUrl: 'http://127.0.0.1:1234/v1', format: 'openai', local: true },
  { id: 'llamacpp', name: 'llama.cpp', baseUrl: 'http://127.0.0.1:8080/v1', format: 'openai', local: true },
  { id: 'custom-local', name: 'Custom Local', baseUrl: 'http://127.0.0.1:8000/v1', format: 'openai', local: true, custom: true },
]

export const SETTINGS_PROVIDER_PRESETS: ProviderPreset[] = [
  ...CLOUD_PROVIDER_PRESETS.filter(p => !p.custom && p.id !== 'gemini'),
  LOCAL_PROVIDER_PRESETS[0]!,
]

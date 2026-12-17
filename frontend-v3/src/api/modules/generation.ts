import { api } from '../client'

export const generationApi = {
  generateWorld: (prompt: string, language = 'zh-CN') =>
    api<{ ok?: boolean; world_name?: string; world_description?: string; opening_prompt?: string; world?: Record<string, unknown> }>(
      '/generate-world',
      { method: 'POST', body: JSON.stringify({ prompt, language }) },
    ),
  generateRule: (prompt: string, language = 'zh-CN') =>
    api<{ ok?: boolean; rule?: Record<string, unknown>; rule_id?: string }>('/generate-rule', {
      method: 'POST',
      body: JSON.stringify({ prompt, language }),
    }),
  generateCharacter: (prompt: string, ruleId = '') =>
    api<{ ok?: boolean; character?: Record<string, unknown>; character_name?: string }>('/generate-character', {
      method: 'POST',
      body: JSON.stringify({ prompt, rule_id: ruleId }),
    }),
  generateText: (prompt: string, systemHint = '', language = 'zh-CN') =>
    api<{ ok?: boolean; text?: string; content?: string }>('/generate-text', {
      method: 'POST',
      body: JSON.stringify({ prompt, system_hint: systemHint, language }),
    }),
  generateImage: (prompt: string, size = 'square') =>
    api<{ ok?: boolean; asset_id?: string; url?: string; image_url?: string }>('/generated-images', {
      method: 'POST',
      body: JSON.stringify({ prompt, size, kind: 'portrait' }),
    }),
}

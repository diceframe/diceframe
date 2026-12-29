import { api } from '../client'

export interface GeneratedWorldLoreEntry {
  id?: string
  name?: string
  type?: string
  keywords?: string[]
  content?: string
}

export interface GeneratedWorldResponse {
  ok?: boolean
  world_id?: string
  world_name?: string
  description?: string
  starter_scene?: string
  lorebook_count?: number
  world_description?: string
  opening_prompt?: string
  world?: Record<string, unknown>
  draft?: {
    world?: {
      world_id?: string
      name?: string
      description?: string
      default_rule?: string
      fields?: {
        world_setting?: string
        starter_scene?: string
        suggested_difficulty?: string
      }
    }
    lorebook?: {
      name?: string
      entries?: GeneratedWorldLoreEntry[]
    }
  }
  error?: string
}

export interface RuleDraftDiffItem {
  kind: 'field' | 'attribute' | 'special_stat' | 'skill'
  op: 'added' | 'removed' | 'changed'
  key: string
  label: string
  before?: unknown
  after?: unknown
}

export interface AiRuleDraftTurn {
  role: 'user' | 'assistant'
  content: string
}

export interface AiRuleDraftResponse {
  ok?: boolean
  mode?: 'create' | 'refine'
  draft_rule?: Record<string, unknown>
  assistant_reply?: string
  changes?: RuleDraftDiffItem[]
  warnings?: string[]
  validation_errors?: string[]
  error?: string
  error_code?: string
}

export interface ImageGenerationStatus {
  enabled?: boolean
  available?: boolean
  provider?: string
  model?: string
  prompt_char_limit?: number
}

export const generationApi = {
  imageGenerationStatus: () => api<ImageGenerationStatus>('/image-generation'),
  generateWorld: (prompt: string, language?: string, ruleId = '') =>
    api<GeneratedWorldResponse>(
      '/generate-world',
      { method: 'POST', body: JSON.stringify({ prompt, language, ...(ruleId ? { rule_id: ruleId } : {}) }) },
    ),
  generateRule: (prompt: string, language?: string, sourceRuleId = '') =>
    api<{ ok?: boolean; rule?: Record<string, unknown>; rule_id?: string; rule_name?: string; error?: string }>('/generate-rule', {
      method: 'POST',
      body: JSON.stringify({ prompt, language, ...(sourceRuleId ? { source_rule_id: sourceRuleId } : {}) }),
    }),
  aiDraftRule: (payload: {
    prompt: string
    source_rule_id?: string
    current_draft?: Record<string, unknown> | null
    history?: AiRuleDraftTurn[]
    language?: string
  }) =>
    api<AiRuleDraftResponse>('/rules/ai-draft', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  generateCharacter: (prompt: string, ruleId = '', language = '') =>
    api<{ ok?: boolean; character?: Record<string, unknown>; character_name?: string }>('/generate-character', {
      method: 'POST',
      body: JSON.stringify({ prompt, rule_id: ruleId, ...(language ? { language } : {}) }),
    }),
  generateText: (prompt: string, systemHint = '', language?: string) =>
    api<{ ok?: boolean; text?: string; content?: string }>('/generate-text', {
      method: 'POST',
      body: JSON.stringify({ prompt, system_hint: systemHint, language }),
    }),
  generateImage: (
    prompt: string,
    sizeOrOptions: 'square' | 'landscape' | 'portrait' | { purpose?: string; aspect_ratio?: string } = 'square',
  ) => {
    const body = typeof sizeOrOptions === 'string'
      ? {
          prompt,
          purpose: sizeOrOptions === 'landscape' ? 'scene' : 'avatar',
          aspect_ratio: sizeOrOptions === 'landscape' ? '16:9' : sizeOrOptions === 'portrait' ? '3:4' : '1:1',
        }
      : {
          prompt,
          purpose: sizeOrOptions.purpose || 'freeform',
          aspect_ratio: sizeOrOptions.aspect_ratio || '1:1',
        }
    return api<{ ok?: boolean; asset_id?: string; reference?: string; url?: string; image_url?: string }>('/generated-images', {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },
}

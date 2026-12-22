import { api, apiBlob } from '../client'
import type { CharacterCard } from '../types'

export const charactersApi = {
  listCards: () => api<{ cards: CharacterCard[] }>('/character-cards'),
  createCard: (payload: Record<string, unknown>) =>
    api<{ ok?: boolean; card?: CharacterCard }>('/character-cards', { method: 'POST', body: JSON.stringify(payload) }),
  updateCard: (id: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/character-cards/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(payload) }),
  updateCardProfile: (id: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean }>(`/character-cards/${encodeURIComponent(id)}/profile`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteCard: (id: string) => api<{ ok?: boolean }>(`/character-cards/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  importCards: (payload: FormData | Record<string, unknown>) =>
    api<{ ok?: boolean; imported?: number; cards?: CharacterCard[]; card?: CharacterCard; nsfw_warning?: boolean }>('/character-cards/import', {
      method: 'POST',
      body: payload instanceof FormData ? payload : JSON.stringify(payload),
    }),
  issuePassport: (label: string) =>
    api<{ ok?: boolean; token?: string; passport?: Record<string, unknown> }>('/player-passports', {
      method: 'POST',
      body: JSON.stringify({ label }),
    }),
  verifyPassport: (token: string) =>
    api<{ ok?: boolean; passport?: Record<string, unknown> }>('/player-passports/me', {
      headers: { 'X-Player-Passport': token },
    }),
  exportCards: (cardIds: string[]) => apiBlob('/character-cards/export', { method: 'POST', body: JSON.stringify({ card_ids: cardIds }) }),
  characterSchema: (ruleId: string, language = '') => {
    const qs = language ? `?language=${encodeURIComponent(language)}` : ''
    return api<{
      ok?: boolean
      error?: string
      rule_meta?: Record<string, unknown>
      rule_attrs?: Array<{ key: string; name?: string; name_en?: string; display_name?: string; min?: number; max?: number; default?: number }>
      rule_attrs_total?: number | null
      skill_pool?: Array<string | Record<string, unknown>>
    }>(`/rules/${encodeURIComponent(ruleId)}/character-schema${qs}`)
  },
  builderChoices: (ruleId: string, draft: Record<string, unknown>, language = '') => {
    const qs = language ? `?language=${encodeURIComponent(language)}` : ''
    return api<Record<string, unknown>>(`/rules/${encodeURIComponent(ruleId)}/builder/choices${qs}`, { method: 'POST', body: JSON.stringify(draft) })
  },
  builderValidate: (ruleId: string, draft: Record<string, unknown>, language = '') => {
    const qs = language ? `?language=${encodeURIComponent(language)}` : ''
    return api<{ ok?: boolean; valid?: boolean; errors?: string[] }>(
      `/rules/${encodeURIComponent(ruleId)}/builder/validate${qs}`,
      { method: 'POST', body: JSON.stringify(draft) },
    )
  },
  builderRollAbilities: (ruleId: string) =>
    api<{ ok?: boolean; values?: number[]; total_sum?: number }>(`/rules/${encodeURIComponent(ruleId)}/builder/roll-abilities`, { method: 'POST', body: '{}' }),
  builderFinalize: (ruleId: string, draft: Record<string, unknown>, language = '') => {
    const qs = language ? `?language=${encodeURIComponent(language)}` : ''
    return api<{ ok?: boolean; character?: Record<string, unknown>; error?: string }>(
      `/rules/${encodeURIComponent(ruleId)}/builder/finalize${qs}`,
      { method: 'POST', body: JSON.stringify(draft) },
    )
  },
  listAvatars: () =>
    api<{ ok?: boolean; avatars?: Array<{ asset_id: string; url?: string; file_name?: string; created_at?: string }> }>('/avatars'),
  uploadAvatar: (payload: { file_data: string; file_name: string }) =>
    api<{ ok?: boolean; asset_id?: string; url?: string; path?: string; portrait?: { kind?: string; asset_id?: string; url?: string; path?: string } }>('/avatars', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteAvatar: (assetId: string) =>
    api<{ ok?: boolean }>(`/avatars/${encodeURIComponent(assetId)}`, { method: 'DELETE' }),
  cardAdvancementPreview: (cardId: string, choices: Record<string, unknown> = {}) =>
    api<Record<string, unknown>>(`/character-cards/${encodeURIComponent(cardId)}/advancement/preview`, {
      method: 'POST',
      body: JSON.stringify({ choices }),
    }),
  cardAdvancementApply: (cardId: string, payload: Record<string, unknown>) =>
    api<Record<string, unknown>>(`/character-cards/${encodeURIComponent(cardId)}/advancement/apply`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
}

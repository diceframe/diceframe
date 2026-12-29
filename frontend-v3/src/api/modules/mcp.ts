import { api, apiBlob } from '../client'

export interface McpTokenEntry {
  id: string
  label: string
  owner_id: string
  domains: string[]
  allow_write: boolean
  allow_disclosure: boolean
  allow_external: boolean
  allow_destructive: boolean
  created_at: string
  last_seen_at: string
  expires_at: string
  expired: boolean
}

export interface McpClientConfigs {
  http_mcp: Record<string, unknown>
  stdio_bridge: Record<string, unknown>
  cli_and_skill: {
    env: Record<string, string>
    fetch_skill_command: string
    search_command: string
  }
}

export interface McpTokensListResponse {
  ok: boolean
  tokens: McpTokenEntry[]
  available_domains: string[]
  endpoint: string
  skill_endpoint: string
  capabilities_endpoint: string
  client_configs: McpClientConfigs
}

export interface McpTokenCreatePayload {
  label: string
  domains: string[]
  allow_write: boolean
  allow_disclosure: boolean
  allow_external: boolean
  allow_destructive: boolean
  expires_in_hours?: number | null
}

export interface McpTokenCreateResponse {
  ok: boolean
  token: string
  entry: McpTokenEntry
  client_configs: McpClientConfigs
}

export const mcpApi = {
  listTokens: () => api<McpTokensListResponse>('/mcp/tokens', { cache: 'no-store' }),
  createToken: (payload: McpTokenCreatePayload) =>
    api<McpTokenCreateResponse>('/mcp/tokens', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  revokeToken: (tokenId: string) =>
    api<{ ok: boolean }>(`/mcp/tokens/${encodeURIComponent(tokenId)}`, {
      method: 'DELETE',
    }),
  downloadSkill: () => apiBlob('/mcp/skill'),
}

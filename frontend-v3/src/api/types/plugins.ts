export interface PluginRuntimeStatus {
  runtime_id?: string
  state?: 'registered' | 'failed' | 'disabled' | 'pending' | string
  error?: string
  checked_at?: number | null
}

export interface PluginInfo {
  id: string
  name: string
  version?: string
  description?: string
  plugin_type?: string
  running?: boolean
  enabled?: boolean
  status?: string
  has_entrypoint?: boolean
  source?: string
  has_builtin?: boolean
  builtin_version?: string
  permissions?: string[]
  config?: Record<string, unknown>
  risk_level?: string
  runtime_status?: PluginRuntimeStatus
  [key: string]: unknown
}

export interface MarketplaceItem {
  id: string
  name?: string
  version?: string
  approved_version?: string
  approved_release_tag?: string
  approved_commit?: string
  author?: string
  description?: string
  plugin_type?: string
  stars?: number
  installed?: boolean
  installed_version?: string
  installed_source?: string
  has_update?: boolean
  update_available?: boolean
  trust_level?: string
  repository_url?: string
  homepage?: string
  tags?: string[]
  stats?: { downloads_total?: number; rating_average?: number; likes?: number }
  [key: string]: unknown
}

export interface MirrorSource {
  id?: string
  name: string
  raw_prefix?: string
  clone_prefix?: string
  url?: string
  enabled?: boolean
  priority?: number
}

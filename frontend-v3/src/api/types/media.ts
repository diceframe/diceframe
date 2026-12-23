export interface SceneImageRef {
  kind: 'builtin' | 'upload' | 'plugin' | 'asset' | 'generated'
  id?: string
  asset_id?: string
  plugin_id?: string
  path?: string
}

export interface CharacterPortrait {
  kind?: 'builtin' | 'upload' | 'plugin' | 'generated'
  id?: string
  asset_id?: string
  plugin_id?: string
  path?: string
  url?: string
  value?: string
}

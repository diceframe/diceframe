export type MapRouteTone =
  | 'primary'
  | 'secondary'
  | 'teal'
  | 'olive'
  | 'amber'
  | 'crimson'
  | 'violet'
  | 'muted'

export type MapLayoutStyle = 'auto' | 'station' | 'dot'

export interface MapBackgroundSelection {
  kind: 'auto' | 'none' | 'builtin' | 'upload' | 'plugin' | 'generated'
  id?: string
  asset_id?: string
  map_id?: string
}

export interface MapBackgroundOption {
  id: string
  kind: MapBackgroundSelection['kind']
  name: string
  description?: string
  plugin_name?: string
  url?: string
  selection?: MapBackgroundSelection
}

export interface MapBand {
  id: string
  label: string
  y: number
  divider_after?: number
  route_group?: string
}

export interface MapRouteGroup {
  id: string
  label: string
  tone: MapRouteTone
  priority?: number
}

export interface MapEdgeStyle {
  from: string
  to: string
  group?: string
}

export interface MapLocation {
  id?: string
  name: string
  connected_to?: string[]
  content?: string
  description?: string
  summary?: string
  keywords?: string[]
  source?: 'lorebook' | 'plugin' | string
  plugin_id?: string
  plugin_name?: string
  x?: number
  y?: number
  short_name?: string
  glyph?: string
  hub?: boolean
  band?: string
  icon_url?: string
  image_url?: string
  [key: string]: unknown
}

export interface MapAsset {
  id: string
  ref?: string
  name?: string
  description?: string
  plugin_id?: string
  plugin_name?: string
  path?: string
  url?: string
}

export interface MapDefinition {
  id: string
  source_id?: string
  name: string
  description?: string
  mode: 'graph' | string
  layout_style?: MapLayoutStyle
  plugin_id?: string
  plugin_name?: string
  background?: MapAsset | null
  default_view?: { x?: number; y?: number; zoom?: number }
  bands?: MapBand[]
  route_groups?: MapRouteGroup[]
  edges?: MapEdgeStyle[]
}

export interface MapData {
  schema_version?: number
  map_mode?: 'graph' | string
  visibility_hint?: '' | 'no_visible_locations' | 'players_see_no_locations'
  locations: MapLocation[]
  current_scene?: string
  current_location_id?: string
  active_map?: MapDefinition | null
  background_selection?: MapBackgroundSelection
  background_options?: MapBackgroundOption[]
  assets?: {
    icons?: MapAsset[]
    scenes?: MapAsset[]
  }
  capabilities?: {
    can_expand?: boolean
    can_edit?: boolean
    has_background?: boolean
    has_plugin_assets?: boolean
  }
  [key: string]: unknown
}

export interface TravelEstimate {
  unit: 'hour' | 'day'
  value: number
}

export interface TravelDestination {
  ref: string
  miles: number | null
  minutes: number | null
  estimate: TravelEstimate | null
  segments: number
  surfaces: string[]
  route: string[]
  marker: string
}

export interface TravelRequestRow {
  request_id: string
  operation_id?: string
  requested_by: string
  actor_id: string
  destination: string
  transport: string
  pace: string
  status: 'pending' | 'rejected' | string
  reason: string
  requested_at: number
  preview?: TravelDestination
}

export interface TravelOptions {
  ok: boolean
  code?: string
  error?: string
  origin?: string
  map_name?: string
  transport?: string
  pace?: string
  transports?: string[]
  paces?: string[]
  destinations: TravelDestination[]
  unreachable: string[]
  request?: TravelRequestRow | null
}

export interface TravelMutation {
  ok: boolean
  code?: string
  error?: string
  pending?: boolean
  duplicate?: boolean
  approved?: boolean
  request?: TravelRequestRow
}

export interface TacticalSceneWall {
  canonical_id: string
  endpoints?: { x0: number; y0: number; x1: number; y1: number }
  coords?: number[]
  direction?: number
  door?: number
  door_state?: number
  ds?: number
}

export interface TacticalSceneLight {
  canonical_id: string
  position?: { x: number; y: number }
  rotation?: number
  radius?: { dim?: number; bright?: number } | number
  color?: string
  intensity?: number
  angle?: number
  hidden?: boolean
}

export interface TacticalSceneToken {
  canonical_id: string
  name?: string
  display?: { name?: string; [key: string]: unknown }
  position: { x: number; y: number; elevation?: number }
  size: { width: number; height: number }
  rotation?: number
  alpha?: number
  disposition?: number | string
  hidden?: boolean
  locked?: boolean
  texture?: { asset_id?: string; source_path?: string } | null
  bars?: Record<string, { value?: number | null; max?: number | null; label?: string }>
  actor_ref?: Record<string, unknown> | null
}

export interface TacticalSceneProjection {
  canonical_id: string
  display_name?: string
  dimensions: { width: number; height: number; padding: number; offset_x: number; offset_y: number }
  grid: { type: string; size: number; distance: number; units: string; color?: string; alpha?: number }
  environment?: { darkness?: number; global_illumination?: boolean }
  background?: { source_path?: string; asset_id?: string } | null
  foreground?: { source_path?: string; asset_id?: string } | null
  placeables: {
    tokens: Record<string, TacticalSceneToken>
    walls?: Record<string, TacticalSceneWall>
    lights?: Record<string, TacticalSceneLight>
    notes?: Record<string, { canonical_id: string; position?: { x: number; y: number }; text?: string }>
  }
}

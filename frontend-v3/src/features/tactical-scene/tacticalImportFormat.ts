import {
  TACTICAL_IMPORT_MAX_BYTES,
  createBlankSceneDocument,
  createLightDocument,
  createWallDocument,
  makePlaceableId,
} from './tacticalDocument'

export type InspectedImportResult =
  | { ok: true; format: 'portable' | 'foundry' | 'uvtt'; payload: Record<string, unknown> }
  | { ok: false; errorKey: 'tacticalImportZipUnsupported' | 'tacticalImportTooLarge' | 'tacticalImportInvalidJson' }

export function isZipBytes(bytes: Uint8Array): boolean {
  return bytes.length >= 4 && bytes[0] === 0x50 && bytes[1] === 0x4b && (bytes[2] === 0x03 || bytes[2] === 0x05)
}

export function convertUniversalVttToScene(
  raw: Record<string, unknown>,
  fileName: string,
): Record<string, unknown> {
  const res = (raw.resolution && typeof raw.resolution === 'object' ? raw.resolution : {}) as Record<string, unknown>
  const ppg = Math.max(20, Number(res.pixels_per_grid || 100))
  const mapSize = (res.map_size && typeof res.map_size === 'object' ? res.map_size : {}) as Record<string, unknown>
  const width = Math.max(400, Math.round(Number(mapSize.x || 14) * ppg))
  const height = Math.max(400, Math.round(Number(mapSize.y || 10) * ppg))
  const title = fileName.replace(/\.(dd2vtt|uvtt|json)$/i, '') || 'Imported UVTT Scene'
  const scene = createBlankSceneDocument(makePlaceableId('scene'), title)
  scene.dimensions = {
    width,
    height,
    padding: 0.1,
    offset_x: 0,
    offset_y: 0,
    initial_view: { x: Math.round(width / 2), y: Math.round(height / 2), zoom: 1 },
  }
  scene.grid = { type: 'square', size: ppg, scale: 1, units: 'ft', color: '', alpha: 0.25, distance: 5 }

  const walls: Record<string, Record<string, unknown>> = {}
  const los = Array.isArray(raw.line_of_sight) ? raw.line_of_sight : []
  let wallIdx = 0
  for (const chain of los) {
    if (!Array.isArray(chain)) continue
    for (let i = 0; i < chain.length - 1; i += 1) {
      const a = chain[i] as Record<string, unknown>
      const b = chain[i + 1] as Record<string, unknown>
      if (typeof a?.x !== 'number' || typeof a?.y !== 'number' || typeof b?.x !== 'number' || typeof b?.y !== 'number') continue
      const id = `wall-uvtt-${++wallIdx}`
      walls[id] = createWallDocument({
        canonical_id: id,
        endpoints: { x0: Math.round(a.x * ppg), y0: Math.round(a.y * ppg), x1: Math.round(b.x * ppg), y1: Math.round(b.y * ppg) },
        door: 0,
      })
    }
  }
  const portals = Array.isArray(raw.portals) ? raw.portals : []
  let doorIdx = 0
  for (const portal of portals) {
    const rec = portal as Record<string, unknown>
    const bounds = Array.isArray(rec.bounds) ? rec.bounds : []
    if (bounds.length < 2) continue
    const a = bounds[0] as Record<string, unknown>
    const b = bounds[1] as Record<string, unknown>
    if (typeof a?.x !== 'number' || typeof a?.y !== 'number' || typeof b?.x !== 'number' || typeof b?.y !== 'number') continue
    const id = `door-uvtt-${++doorIdx}`
    walls[id] = createWallDocument({
      canonical_id: id,
      endpoints: { x0: Math.round(a.x * ppg), y0: Math.round(a.y * ppg), x1: Math.round(b.x * ppg), y1: Math.round(b.y * ppg) },
      door: 1,
      door_state: rec.closed === false ? 1 : 0,
    })
  }
  const lights: Record<string, Record<string, unknown>> = {}
  const rawLights = Array.isArray(raw.lights) ? raw.lights : []
  let lightIdx = 0
  for (const l of rawLights) {
    const rec = l as Record<string, unknown>
    const pos = rec.position as Record<string, unknown> | undefined
    if (typeof pos?.x !== 'number' || typeof pos?.y !== 'number') continue
    const id = `light-uvtt-${++lightIdx}`
    const rangeCells = Math.max(1, Number(rec.range || 6))
    const rawColor = String(rec.color || '').replace(/^ff/i, '')
    const hexColor = /^[0-9a-fA-F]{6}$/u.test(rawColor) ? `#${rawColor}` : '#ffd27f'
    lights[id] = createLightDocument({
      canonical_id: id,
      position: { x: Math.round(pos.x * ppg), y: Math.round(pos.y * ppg) },
      radius: { dim: Math.round(rangeCells * 5), bright: Math.round(rangeCells * 2.5) },
      color: hexColor,
      intensity: Math.max(0.1, Math.min(1, Number(rec.intensity ?? 0.7))),
    })
  }
  const placeables = scene.placeables as Record<string, unknown>
  placeables.walls = walls
  placeables.lights = lights
  return scene
}

export async function inspectTacticalImportFile(file: File): Promise<InspectedImportResult> {
  if (file.size > TACTICAL_IMPORT_MAX_BYTES) {
    return { ok: false, errorKey: 'tacticalImportTooLarge' }
  }
  if (/\.zip$/i.test(file.name) || file.type === 'application/zip' || file.type === 'application/x-zip-compressed') {
    return { ok: false, errorKey: 'tacticalImportZipUnsupported' }
  }
  const head = new Uint8Array(await file.slice(0, 4).arrayBuffer())
  if (isZipBytes(head)) {
    return { ok: false, errorKey: 'tacticalImportZipUnsupported' }
  }
  let parsed: unknown
  try {
    parsed = JSON.parse(await file.text())
  } catch {
    return { ok: false, errorKey: 'tacticalImportInvalidJson' }
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { ok: false, errorKey: 'tacticalImportInvalidJson' }
  }
  const obj = parsed as Record<string, unknown>
  const isUvtt = /\.(dd2vtt|uvtt)$/i.test(file.name) || (typeof obj.format === 'number' && typeof obj.resolution === 'object')
  if (isUvtt) {
    return { ok: true, format: 'uvtt', payload: convertUniversalVttToScene(obj, file.name) }
  }
  const isFoundry = !('canonical_id' in obj) && !('tactical_scene' in obj) && ('walls' in obj || 'tokens' in obj || 'grid' in obj || 'name' in obj)
  return { ok: true, format: isFoundry ? 'foundry' : 'portable', payload: obj }
}

import { describe, expect, it } from 'vitest'
import {
  convertUniversalVttToScene,
  inspectTacticalImportFile,
  isZipBytes,
} from './tacticalImportFormat'
import { WALL_BLOCKS_RESTRICTION } from './tacticalDocument'

function makeFile(parts: BlobPart[], name: string, type = 'application/octet-stream'): File {
  return new File(parts, name, { type })
}

describe('tacticalImportFormat', () => {
  it('detects ZIP magic bytes accurately', () => {
    expect(isZipBytes(new Uint8Array([0x50, 0x4b, 0x03, 0x04]))).toBe(true)
    expect(isZipBytes(new Uint8Array([0x50, 0x4b, 0x05, 0x06]))).toBe(true)
    expect(isZipBytes(new Uint8Array([0x7b, 0x22, 0x61, 0x22]))).toBe(false)
    expect(isZipBytes(new Uint8Array([0x50, 0x4b]))).toBe(false)
  })

  it('rejects .zip files cleanly without crashing JSON.parse', async () => {
    const zipBytes = new Uint8Array([0x50, 0x4b, 0x03, 0x04, 0x14, 0x00, 0x00, 0x00])
    const byExt = makeFile([zipBytes], 'battlemap.zip', 'application/zip')
    const byMagic = makeFile([zipBytes], 'disguised.json', 'application/json')

    await expect(inspectTacticalImportFile(byExt)).resolves.toEqual({
      ok: false,
      errorKey: 'tacticalImportZipUnsupported',
    })
    await expect(inspectTacticalImportFile(byMagic)).resolves.toEqual({
      ok: false,
      errorKey: 'tacticalImportZipUnsupported',
    })
  })

  it('rejects malformed JSON cleanly', async () => {
    const broken = makeFile(['{ not valid json'], 'broken.json', 'application/json')
    await expect(inspectTacticalImportFile(broken)).resolves.toEqual({
      ok: false,
      errorKey: 'tacticalImportInvalidJson',
    })
  })

  it('detects and converts .dd2vtt (Universal VTT) files with walls, doors, and lights', async () => {
    const uvtt = {
      format: 0.3,
      resolution: { map_size: { x: 20, y: 12 }, pixels_per_grid: 70 },
      line_of_sight: [
        [{ x: 1, y: 1 }, { x: 4, y: 1 }, { x: 4, y: 5 }],
      ],
      portals: [
        { bounds: [{ x: 2, y: 1 }, { x: 3, y: 1 }], closed: true },
      ],
      lights: [
        { position: { x: 5, y: 4 }, range: 6, intensity: 0.8, color: 'ffffb85c' },
      ],
    }
    const file = makeFile([JSON.stringify(uvtt)], 'dungeon.dd2vtt', 'application/json')
    const res = await inspectTacticalImportFile(file)
    expect(res.ok).toBe(true)
    if (!res.ok) return
    expect(res.format).toBe('uvtt')
    expect(res.payload.display_name).toBe('dungeon')
    expect((res.payload.dimensions as Record<string, unknown>).width).toBe(1400)
    expect((res.payload.dimensions as Record<string, unknown>).height).toBe(840)

    const placeables = res.payload.placeables as Record<string, Record<string, Record<string, unknown>>>
    const walls = Object.values(placeables.walls)
    expect(walls).toHaveLength(3) // 2 wall segments + 1 door portal
    const door = walls.find(w => w.door === 1)
    expect(door?.door_state).toBe(0)
    expect((door?.restrictions as Record<string, number>).move).toBe(WALL_BLOCKS_RESTRICTION)

    const lights = Object.values(placeables.lights)
    expect(lights).toHaveLength(1)
    expect(lights[0].color).toBe('#ffb85c')
  })

  it('distinguishes Foundry scene JSON from portable DiceFrame scene JSON', async () => {
    const foundryFile = makeFile(
      [JSON.stringify({ name: 'Tavern', grid: { size: 100 }, walls: [] })],
      'fvtt-Scene-tavern.json',
      'application/json',
    )
    const portableFile = makeFile(
      [JSON.stringify({ schema_version: 1, kind: 'scene', canonical_id: 'tavern-1', display_name: 'Tavern' })],
      'portable.json',
      'application/json',
    )

    const foundryRes = await inspectTacticalImportFile(foundryFile)
    const portableRes = await inspectTacticalImportFile(portableFile)

    expect(foundryRes.ok && foundryRes.format).toBe('foundry')
    expect(portableRes.ok && portableRes.format).toBe('portable')
  })

  it('convertUniversalVttToScene falls back safely when optional fields are omitted', () => {
    const scene = convertUniversalVttToScene({}, 'empty.uvtt')
    expect(scene.display_name).toBe('empty')
    expect((scene.dimensions as Record<string, unknown>).width).toBe(1400)
  })
})

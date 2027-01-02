import catalog from '../../../public/assets/battlemap/manifest.json'
import { battlemapGenre } from './battlemapGenre'
import { extractProceduralMapSpec, type ProceduralMapGenre, type ProceduralMapTheme } from './proceduralMapSpec'

export interface Skin {
  genre: string
  theme: ProceduralMapTheme
  bind: Record<'floor' | 'wall' | 'rough' | 'water' | 'door' | 'low' | 'light', string>
  patch: string
  patchAlpha?: number
  floorSpan: number
  blur: number
  wallTint: string
  wallEdge: string
  waterAlpha: number
  glow: boolean
  shore: string[]
  lip: string[]
  fringe: string[]
  sets: string[]
  favour: string[]
  wallDensity: number
  scatterDensity: number
  decalAlpha: number
  grade: string
  lightColor: string
}

export interface BattlemapManifest {
  tiles: Record<string, string>
  decals: Record<string, string>
  props: Record<string, string>
  skins: Record<string, Skin>
}

export interface SkinPack {
  id: string
  skin: Skin
  art: Record<string, HTMLCanvasElement>
}

const ready = new Map<string, SkinPack>()
const pending = new Map<string, Promise<boolean>>()
const images = new Map<string, Promise<HTMLCanvasElement>>()
// V3 disables publicDir. Let Vite fingerprint the URLs without decoding unused skins.
const pathsByFile = import.meta.glob<string>('../../../public/assets/battlemap/**/*.webp', {
  eager: true, query: '?url&no-inline', import: 'default',
})

// Lossy chroma subsampling can reintroduce saturated edges on dark pixels.
// Clamp HSV saturation once per decoded source, leaving alpha untouched.
function limitSaturation(img: HTMLImageElement, cap: number) {
  const canvas = document.createElement('canvas')
  canvas.width = img.naturalWidth
  canvas.height = img.naturalHeight
  const ctx = canvas.getContext('2d')!
  ctx.drawImage(img, 0, 0)
  const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height)
  const data = pixels.data
  for (let i = 0; i < data.length; i += 4) {
    const min = Math.ceil((1 - cap) * Math.max(data[i], data[i + 1], data[i + 2]))
    for (let c = i; c < i + 3; c++) data[c] = Math.max(min, data[c])
  }
  ctx.putImageData(pixels, 0, 0)
  return canvas
}

function load(path: string, cap: number) {
  if (!images.has(path)) {
    const img = new Image()
    const url = pathsByFile['../../../public/assets/battlemap/' + path]
    if (!url) throw new Error(path)
    img.src = url
    images.set(path, img.decode().then(() => limitSaturation(img, cap)).catch(error => {
      images.delete(path)
      throw error
    }))
  }
  return images.get(path)!
}

const extensions = new Map<string, SkinPack>()
let revision = 0

function packKey(ruleId: string, theme: ProceduralMapTheme) {
  return JSON.stringify([ruleId, theme])
}

export function loadedSkin(theme: ProceduralMapTheme, ruleId = '', genre?: ProceduralMapGenre) {
  if (genre) return ready.get(genre + '/' + theme)
  return extensions.get(packKey(ruleId, theme)) ?? ready.get(battlemapGenre(ruleId) + '/' + theme)
}

function references(skin: Skin) {
  return new Set([...Object.values(skin.bind), skin.patch, ...skin.lip,
    ...skin.shore, ...skin.fringe, ...skin.sets, ...skin.favour])
}

const data = catalog as BattlemapManifest
const paths = { ...data.tiles, ...data.decals, ...data.props }

function builtinArt(name: string) {
  return load(paths[name], data.tiles[name] ? 0.52 : 0.66)
}

// Register at plugin startup. The host resolves private paths and owns any
// temporary URLs. Unspecified assets and topologies inherit the builtin pack.
export async function registerBattlemapManifest(
  ruleId: string,
  manifest: BattlemapManifest,
  resolveImage: (path: string) => Promise<HTMLImageElement>,
) {
  const entries = Object.entries(manifest.skins)
  const keys = entries.map(([, skin]) => packKey(ruleId, skin.theme))
  if (!ruleId.trim() || !keys.length || new Set(keys).size !== keys.length) {
    throw new Error('Invalid battlemap registration')
  }
  const sources = new Map(Object.entries({ ...manifest.tiles, ...manifest.props, ...manifest.decals }))
  const assets = new Map<string, Promise<HTMLCanvasElement>>()
  const packs = await Promise.all(entries.map(async ([name, skin]) => {
    const art: SkinPack['art'] = Object.create(null)
    for (const set of [skin.sets, skin.favour, skin.lip, skin.fringe, skin.shore]) {
      if (!set.length) throw new Error(name)
    }
    await Promise.all([...references(skin)].map(async id => {
      const path = sources.get(id)
      if (!assets.has(id)) {
        assets.set(id, path
          ? resolveImage(path).then(img => limitSaturation(img, manifest.tiles[id] ? 0.52 : 0.66))
          : builtinArt(id))
      }
      art[id] = await assets.get(id)!
    }))
    return { id: 'extension/' + (++revision), skin, art }
  }))
  if (keys.some(key => extensions.has(key))) throw new Error('Duplicate battlemap registration')
  keys.forEach((key, i) => extensions.set(key, packs[i]))
  return () => keys.forEach((key, i) => {
    if (extensions.get(key) === packs[i]) extensions.delete(key)
  })
}

async function resolvePack(key: string) {
  const entry = Object.entries(data.skins).find(([, s]) => s.genre + '/' + s.theme === key)
  if (!entry) return false
  const [id, skin] = entry
  const art: SkinPack['art'] = {}
  await Promise.all([...references(skin)].map(async name => {
    art[name] = await builtinArt(name)
  }))
  ready.set(key, { id, skin, art })
  return true
}

export function skinLightColor(genre: ProceduralMapGenre, theme: ProceduralMapTheme): string {
  const entry = Object.values(data.skins).find(s => s.genre === genre && s.theme === theme)
  return entry?.lightColor || ''
}

export async function prepareSkin(scene: unknown, ruleId?: string): Promise<boolean> {
  const spec = extractProceduralMapSpec(scene)
  if (!spec || typeof Image === 'undefined') return false
  const resolvedGenre = spec.genre || battlemapGenre(ruleId)
  const key = resolvedGenre + '/' + spec.theme
  if (loadedSkin(spec.theme, ruleId, spec.genre)) return true
  if (!pending.has(key)) {
    pending.set(key, resolvePack(key).catch(() => false).finally(() => pending.delete(key)))
  }
  return pending.get(key)!
}

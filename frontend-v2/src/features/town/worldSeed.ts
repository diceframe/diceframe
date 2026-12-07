import type {
  BiomeType,
  CropPlot,
  InventoryItem,
  MarketPrice,
  TileKind,
  TownNpc,
  TownSaveData,
  TownStructure,
} from './types'

/** Mulberry32 deterministic PRNG so any seed produces the exact same town layout. */
function hashSeed(input: string): number {
  let h = 2166136261 >>> 0
  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return h >>> 0
}

function createRng(seed: string): () => number {
  let state = hashSeed(seed || 'MIST-2026')
  return () => {
    state |= 0
    state = (state + 0x6d2b79f5) | 0
    let t = Math.imul(state ^ (state >>> 15), 1 | state)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export const DEFAULT_TOWN_WIDTH = 34
export const DEFAULT_TOWN_HEIGHT = 24

export function tileIndex(tx: number, ty: number, width: number): number {
  return ty * width + tx
}

export function generateTownFromSeed(options: {
  id: string
  name: string
  seed: string
  biome: BiomeType
  initialGazette: string[]
}): TownSaveData {
  const width = DEFAULT_TOWN_WIDTH
  const height = DEFAULT_TOWN_HEIGHT
  const rng = createRng(`${options.seed}:${options.biome}`)
  const tiles: TileKind[] = new Array<TileKind>(width * height).fill('grass')

  const setTile = (tx: number, ty: number, kind: TileKind) => {
    if (tx < 0 || ty < 0 || tx >= width || ty >= height) return
    tiles[tileIndex(tx, ty, width)] = kind
  }
  const getTile = (tx: number, ty: number): TileKind => {
    if (tx < 0 || ty < 0 || tx >= width || ty >= height) return 'water'
    return tiles[tileIndex(tx, ty, width)] ?? 'grass'
  }

  // 1. Sprinkle meadow wildflowers
  for (let y = 1; y < height - 1; y++) {
    for (let x = 1; x < width - 1; x++) {
      if (rng() < 0.11) setTile(x, y, 'grass_flower')
    }
  }

  // 2. Carve river or lake based on biome + seed wobble
  if (options.biome === 'lakeside') {
    const cx = 24 + Math.floor(rng() * 3)
    const cy = 17 + Math.floor(rng() * 2)
    for (let y = 13; y < height - 1; y++) {
      for (let x = 19; x < width - 1; x++) {
        const dx = (x - cx) / 5.2
        const dy = (y - cy) / 3.4
        if (dx * dx + dy * dy <= 1.05 + (rng() - 0.5) * 0.16) {
          setTile(x, y, 'water')
        }
      }
    }
  } else {
    let rx = 14 + Math.floor(rng() * 3)
    for (let y = 0; y < height; y++) {
      // Keep river straight across the main avenue bridge zone (y = 9..14)
      if ((y < 9 || y > 14) && y % 4 === 0 && rng() < 0.55) {
        rx = Math.max(12, Math.min(18, rx + (rng() < 0.5 ? -1 : 1)))
      }
      setTile(rx, y, 'water')
      setTile(rx + 1, y, 'water')
    }
  }

  // 3. Stamp plaza & main roads (connecting homestead west <-> town plaza east)
  const plazaX = 21
  const plazaY = 9
  for (let y = plazaY; y <= plazaY + 4; y++) {
    for (let x = plazaX; x <= plazaX + 6; x++) {
      setTile(x, y, 'stone_path')
    }
  }

  // Horizontal avenue from farmstead (x=5) to plaza (x=27) at y=11
  for (let x = 4; x <= 28; x++) {
    for (let dy = 0; dy <= 1; dy++) {
      const y = 11 + dy
      if (getTile(x, y) === 'water') {
        setTile(x, y, 'bridge')
      } else if (x >= plazaX) {
        setTile(x, y, 'stone_path')
      } else {
        setTile(x, y, 'dirt_path')
      }
    }
  }

  // Vertical farm lane & market connector
  for (let y = 6; y <= 17; y++) {
    if (getTile(7, y) !== 'water') setTile(7, y, 'dirt_path')
  }
  for (let y = 6; y <= 16; y++) {
    if (getTile(24, y) !== 'water') setTile(24, y, 'stone_path')
  }

  // 4. Stamp landmarks with guaranteed entry clearance
  const structures: TownStructure[] = [
    { id: 'b-farmhouse', kind: 'farmhouse', tx: 4, ty: 4, width: 3, height: 2, labelKey: 'farmhouse', emitsLight: true },
    { id: 'b-tavern', kind: 'tavern', tx: 19, ty: 4, width: 3, height: 2, labelKey: 'tavern', emitsLight: true },
    { id: 'b-smithy', kind: 'smithy', tx: 26, ty: 4, width: 3, height: 2, labelKey: 'smithy', emitsLight: true },
    { id: 'b-store', kind: 'general_store', tx: 26, ty: 14, width: 3, height: 2, labelKey: 'general_store', emitsLight: true },
    { id: 'b-board', kind: 'notice_board', tx: 23, ty: 9, width: 1, height: 1, labelKey: 'notice_board' },
    // Street lamps that glow warmly at dusk/night
    { id: 'lamp-1', kind: 'lamp', tx: 8, ty: 10, width: 1, height: 1, emitsLight: true },
    { id: 'lamp-2', kind: 'lamp', tx: 20, ty: 10, width: 1, height: 1, emitsLight: true },
    { id: 'lamp-3', kind: 'lamp', tx: 27, ty: 10, width: 1, height: 1, emitsLight: true },
    { id: 'lamp-4', kind: 'lamp', tx: 23, ty: 14, width: 1, height: 1, emitsLight: true },
    { id: 'barrel-starter', kind: 'brew_barrel', tx: 8, ty: 6, width: 1, height: 1 },
  ]

  // 5. Starter farm plots beside player farmhouse so player can harvest/water right away
  const crops: Record<string, CropPlot> = {}
  for (let y = 14; y <= 16; y++) {
    for (let x = 4; x <= 6; x++) {
      setTile(x, y, y === 14 ? 'soil_wet' : 'soil_dry')
      if (y === 14) {
        crops[`${x},${y}`] = { cropId: 'wheat', stage: 3, wateredToday: true, daysGrown: 3 }
      } else if (y === 15) {
        crops[`${x},${y}`] = { cropId: 'berry', stage: 2, wateredToday: false, daysGrown: 2 }
      }
    }
  }

  // 6. Scatter scenic trees & ore rocks around perimeter without blocking roads/farm/doors
  const occupied = new Set<string>()
  for (const s of structures) {
    for (let dy = -1; dy <= s.height; dy++) {
      for (let dx = -1; dx <= s.width; dx++) {
        occupied.add(`${s.tx + dx},${s.ty + dy}`)
      }
    }
  }
  const treeDensity = options.biome === 'forest' ? 0.22 : 0.11
  let decoSeq = 1
  for (let y = 1; y < height - 1; y++) {
    for (let x = 1; x < width - 1; x++) {
      const k = `${x},${y}`
      if (occupied.has(k)) continue
      if (x >= 3 && x <= 10 && y >= 13 && y <= 18) continue // Keep starter farm open
      const t = getTile(x, y)
      if (t !== 'grass' && t !== 'grass_flower') continue
      const isEdge = x <= 2 || x >= width - 3 || y <= 2 || y >= height - 3
      const roll = rng()
      if ((isEdge && roll < treeDensity * 2.1) || (!isEdge && roll < treeDensity * 0.45)) {
        structures.push({ id: `tree-${decoSeq++}`, kind: 'tree', tx: x, ty: y, width: 1, height: 1 })
        occupied.add(k)
      } else if (x >= 28 && roll > 0.93) {
        structures.push({ id: `rock-${decoSeq++}`, kind: 'rock', tx: x, ty: y, width: 1, height: 1 })
        occupied.add(k)
      }
    }
  }

  const npcs: TownNpc[] = [
    {
      id: 'npc-aelin',
      name: '艾琳',
      roleKey: 'smith',
      accentColor: '#e07a5f',
      hairColor: '#9e2a2b',
      outfitColor: '#4a5568',
      skinColor: '#f7d6bf',
      tx: 27,
      ty: 7,
      homeTx: 27,
      homeTy: 7,
      workTx: 27,
      workTy: 7,
      gold: 640,
      trust: 45,
      mood: 'happy',
      personalityKey: 'smith',
      greetingKey: 'smith',
      memories: ['刚搬来晨雾镇的新邻居，看上去是个实干派。'],
      wantsItemId: 'wheat',
      sellsItemId: 'iron_ore',
      aiTier: 'deep',
    },
    {
      id: 'npc-maeve',
      name: '梅芙',
      roleKey: 'innkeeper',
      accentColor: '#f2cc8f',
      hairColor: '#582f0e',
      outfitColor: '#9b2226',
      skinColor: '#fde2cf',
      tx: 20,
      ty: 7,
      homeTx: 20,
      homeTy: 7,
      workTx: 20,
      workTy: 7,
      gold: 920,
      trust: 55,
      mood: 'happy',
      personalityKey: 'innkeeper',
      greetingKey: 'innkeeper',
      memories: ['欢迎了新入住的农场主，提到了北方商队高价收麦酒的消息。'],
      wantsItemId: 'ale',
      sellsItemId: 'seed_wheat',
      aiTier: 'deep',
    },
    {
      id: 'npc-raven',
      name: '雷文',
      roleKey: 'merchant',
      accentColor: '#81b29a',
      hairColor: '#1d3557',
      outfitColor: '#2b2d42',
      skinColor: '#f2d0b6',
      tx: 25,
      ty: 13,
      homeTx: 25,
      homeTy: 13,
      workTx: 25,
      workTy: 13,
      gold: 1450,
      trust: 25,
      mood: 'serious',
      personalityKey: 'merchant',
      greetingKey: 'merchant',
      memories: ['正密切观察新农场主打算主攻哪条产业链。'],
      wantsItemId: 'berry',
      sellsItemId: 'seed_berry',
      aiTier: 'deep',
    },
    {
      id: 'npc-toby',
      name: '托比',
      roleKey: 'apprentice',
      accentColor: '#63b3ed',
      hairColor: '#b07d3c',
      outfitColor: '#386641',
      skinColor: '#f6d5bc',
      tx: 11,
      ty: 11,
      homeTx: 22,
      homeTy: 12,
      workTx: 10,
      workTy: 12,
      gold: 110,
      trust: 50,
      mood: 'surprised',
      personalityKey: 'apprentice',
      greetingKey: 'apprentice',
      memories: ['想找份靠谱的长期合作合同，攒够本金自己开作坊。'],
      wantsItemId: 'wheat',
      sellsItemId: 'wood',
      aiTier: 'deep',
    },
  ]

  const inventory: InventoryItem[] = [
    { id: 'seed_wheat', nameKey: 'seed_wheat', category: 'seed', quantity: 8, basePrice: 12, icon: 'seed' },
    { id: 'seed_berry', nameKey: 'seed_berry', category: 'seed', quantity: 5, basePrice: 20, icon: 'seed' },
    { id: 'wheat', nameKey: 'wheat', category: 'crop', quantity: 4, basePrice: 28, icon: 'wheat' },
    { id: 'berry', nameKey: 'berry', category: 'crop', quantity: 3, basePrice: 44, icon: 'berry' },
    { id: 'ale', nameKey: 'ale', category: 'product', quantity: 1, basePrice: 95, icon: 'ale' },
    { id: 'wood', nameKey: 'wood', category: 'material', quantity: 10, basePrice: 15, icon: 'wood' },
    { id: 'fence', nameKey: 'fence', category: 'structure', quantity: 6, basePrice: 18, icon: 'fence' },
    { id: 'brew_barrel', nameKey: 'brew_barrel', category: 'structure', quantity: 2, basePrice: 75, icon: 'barrel' },
    { id: 'lamp', nameKey: 'lamp', category: 'structure', quantity: 3, basePrice: 60, icon: 'lamp' },
  ]

  const market: MarketPrice[] = [
    { itemId: 'seed_wheat', price: 12, trend: 'flat', stock: 30 },
    { itemId: 'seed_berry', price: 20, trend: 'flat', stock: 24 },
    { itemId: 'wheat', price: 30, trend: 'up', stock: 12 },
    { itemId: 'berry', price: 46, trend: 'up', stock: 8 },
    { itemId: 'ale', price: 105, trend: 'up', stock: 4 },
    { itemId: 'wood', price: 15, trend: 'flat', stock: 40 },
    { itemId: 'fence', price: 18, trend: 'flat', stock: 20 },
    { itemId: 'lamp', price: 60, trend: 'flat', stock: 10 },
  ]

  const now = Date.now()
  return {
    id: options.id,
    name: options.name,
    seed: options.seed,
    biome: options.biome,
    createdAt: now,
    updatedAt: now,
    width,
    height,
    day: 1,
    season: 'spring',
    minutesOfDay: 450, // 07:30 morning golden light
    weather: 'sunny',
    gold: 360,
    stamina: 100,
    maxStamina: 100,
    playerTx: 7,
    playerTy: 11,
    tiles,
    crops,
    structures,
    inventory,
    npcs,
    contracts: [],
    market,
    gazette: options.initialGazette.map((text, idx) => ({
      id: `init-${idx}`,
      day: 1,
      tag: idx === 1 ? 'market' : 'social',
      text,
    })),
    sandboxEnabled: false,
  }
}

export function randomSeedCode(): string {
  const prefixes = ['MIST', 'VALE', 'DAWN', 'OAK', 'PINE', 'GOLD', 'STAR']
  const prefix = prefixes[Math.floor(Math.random() * prefixes.length)]
  const num = 1000 + Math.floor(Math.random() * 9000)
  return `${prefix}-${num}`
}

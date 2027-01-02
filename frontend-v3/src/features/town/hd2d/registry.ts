/**
 * DiceFrame Worlds HD-2D Declarative Asset & Theme Registry (Clean-Room Original MIT).
 *
 * Designed around an "asset-fill-only" contract:
 * - Every surface, building archetype, interior furniture layout, world prop, and theme skin
 *   is declared here as pure data.
 * - Future worlds (Snow Village, Desert Oasis, Cyberpunk Alley, etc.) can be added solely
 *   by registering a new ThemeSkin + optional drop-in PNG overrides under
 *   `/shared-assets/town-assets/hd2d/<slot>/<id>.png` with zero renderer changes.
 *
 * Universal Pixel Density Lock: HD2D_PPU = 16 pixels per world tile.
 */

export const HD2D_PPU = 16

export type Hd2dThemeId = 'qingyun' | 'mistbrook' | 'snow_village' | 'tropical_island'

export type Hd2dTopology =
  | 'river_valley'
  | 'snow_hollow'
  | 'island_ring'
  | 'peninsula'
  | 'twin_rivers'
  | 'ring_town'

export type MaterialSlotId =
  | 'grass'
  | 'road_stone'
  | 'road_dirt'
  | 'courtyard'
  | 'water'
  | 'wall_plaster'
  | 'wall_timber'
  | 'wall_stone'
  | 'roof_primary'
  | 'roof_secondary'
  | 'roof_accent'
  | 'roof_thatch'
  | 'floor_wood'
  | 'floor_stone'
  | 'wood_plank'
  | 'bridge_deck'

export type RoofStyle =
  | 'song_gable'
  | 'timber_gable'
  | 'hipped'
  | 'spire'
  | 'thatch_gable'
  | 'flat_terrace'

export type FurnitureKind =
  | 'table'
  | 'counter'
  | 'bookshelf'
  | 'forge'
  | 'anvil'
  | 'bed'
  | 'rug'
  | 'crate'
  | 'lantern_stand'
  | 'altar'
  | 'cauldron'
  | 'desk'
  | 'weapon_rack'
  | 'barrel_stack'

export interface InteriorFurnitureSpec {
  kind: FurnitureKind
  /** Normalized offset inside interior floor (-0.42 .. +0.42) */
  nx: number
  nz: number
  rotY?: number
}

export interface BuildingBlueprintDef {
  id: string
  kind: string
  defaultLocationId: string
  widthTiles: number
  depthTiles: number
  wallHeight: number
  roofStyle: RoofStyle
  wallMaterial: MaterialSlotId
  roofMaterial: MaterialSlotId
  floorMaterial: MaterialSlotId
  windowCols: number
  hasChimney?: boolean
  hasPorchLanterns?: boolean
  hasAwning?: boolean
  awningColors?: [string, string]
  furniture: InteriorFurnitureSpec[]
}

export interface ThemePalette {
  grassBase: string
  grassLight: string
  grassDark: string
  flowerA: string
  flowerB: string
  roadStoneA: string
  roadStoneB: string
  roadGrout: string
  roadDirtA: string
  roadDirtB: string
  waterDeep: string
  waterMid: string
  waterFoam: string
  bankEarth: string
  wallPlasterA: string
  wallPlasterB: string
  timberDark: string
  timberMid: string
  stoneWallA: string
  stoneWallB: string
  roofPrimaryA: string
  roofPrimaryB: string
  roofSecondaryA: string
  roofSecondaryB: string
  roofAccentA: string
  roofAccentB: string
  roofThatchA: string
  roofThatchB: string
  foliageA: string
  foliageB: string
  foliageHighlight: string
  trunkColor: string
  windowGlow: string
  lanternGlow: string
  fogDay: string
  fogDusk: string
  fogNight: string
  skyDay: string
  skyDusk: string
  skyNight: string
}

export interface ThemeSkinDef {
  id: Hd2dThemeId
  defaultTopology: Hd2dTopology
  foliageStyle: 'bamboo_willow' | 'autumn_oak' | 'snow_spruce' | 'tropical_palm'
  hasSnow?: boolean
  hasBeachSand?: boolean
  mainRoadMaterial: MaterialSlotId
  palette: ThemePalette
  blueprints: BuildingBlueprintDef[]
}

export interface Hd2dPropDef {
  kind: string
  widthTiles: number
  heightTiles: number
  emitsLight: boolean
  lightColor: number
  lightDistance: number
  walkBlocking: boolean
  /** Optional drop-in pixel PNG override path */
  pngOverrideUrl?: string
}

export const QINGYUN_SKIN: ThemeSkinDef = {
  id: 'qingyun',
  defaultTopology: 'river_valley',
  foliageStyle: 'bamboo_willow',
  mainRoadMaterial: 'road_stone',
  palette: {
    grassBase: '#638c57',
    grassLight: '#7ba668',
    grassDark: '#4d7244',
    flowerA: '#f2d98d',
    flowerB: '#e89588',
    roadStoneA: '#b8beb3',
    roadStoneB: '#9fa89c',
    roadGrout: '#717a70',
    roadDirtA: '#c2ae89',
    roadDirtB: '#a8936e',
    waterDeep: '#287274',
    waterMid: '#3a9491',
    waterFoam: '#b6e6df',
    bankEarth: '#8d866c',
    wallPlasterA: '#ebe4d3',
    wallPlasterB: '#dcd2bd',
    timberDark: '#4a3222',
    timberMid: '#724d34',
    stoneWallA: '#8e9691',
    stoneWallB: '#737c78',
    roofPrimaryA: '#3d4c5c',
    roofPrimaryB: '#2d3947',
    roofSecondaryA: '#4e5f6e',
    roofSecondaryB: '#384654',
    roofAccentA: '#6b473a',
    roofAccentB: '#4f3228',
    roofThatchA: '#c9a661',
    roofThatchB: '#a68341',
    foliageA: '#3f7a49',
    foliageB: '#2d5c38',
    foliageHighlight: '#7cb56b',
    trunkColor: '#593e2b',
    windowGlow: '#ffcf73',
    lanternGlow: '#ff9c3b',
    fogDay: '#c7decb',
    fogDusk: '#d89b72',
    fogNight: '#111b30',
    skyDay: '#9ec5bf',
    skyDusk: '#b87058',
    skyNight: '#0c1528',
  },
  blueprints: [
    {
      id: 'qy_teahouse',
      kind: 'teahouse',
      defaultLocationId: 'tavern',
      widthTiles: 6.4,
      depthTiles: 4.8,
      wallHeight: 2.35,
      roofStyle: 'song_gable',
      wallMaterial: 'wall_plaster',
      roofMaterial: 'roof_primary',
      floorMaterial: 'floor_wood',
      windowCols: 3,
      hasPorchLanterns: true,
      furniture: [
        { kind: 'counter', nx: 0, nz: -0.32 },
        { kind: 'table', nx: -0.26, nz: 0.14 },
        { kind: 'table', nx: 0.26, nz: 0.14 },
        { kind: 'rug', nx: 0, nz: 0.05 },
        { kind: 'lantern_stand', nx: -0.36, nz: -0.28 },
      ],
    },
    {
      id: 'qy_archive',
      kind: 'archive',
      defaultLocationId: 'archive',
      widthTiles: 5.8,
      depthTiles: 4.6,
      wallHeight: 2.45,
      roofStyle: 'song_gable',
      wallMaterial: 'wall_plaster',
      roofMaterial: 'roof_secondary',
      floorMaterial: 'floor_wood',
      windowCols: 3,
      hasPorchLanterns: true,
      furniture: [
        { kind: 'bookshelf', nx: -0.32, nz: -0.32 },
        { kind: 'bookshelf', nx: 0.32, nz: -0.32 },
        { kind: 'table', nx: 0, nz: 0.04 },
        { kind: 'rug', nx: 0, nz: 0.04 },
      ],
    },
    {
      id: 'qy_smithy',
      kind: 'smithy',
      defaultLocationId: 'smithy',
      widthTiles: 5.4,
      depthTiles: 4.2,
      wallHeight: 2.05,
      roofStyle: 'song_gable',
      wallMaterial: 'wall_stone',
      roofMaterial: 'roof_primary',
      floorMaterial: 'floor_stone',
      windowCols: 2,
      hasChimney: true,
      furniture: [
        { kind: 'forge', nx: 0.28, nz: -0.28 },
        { kind: 'anvil', nx: 0, nz: 0.06 },
        { kind: 'crate', nx: -0.32, nz: 0.2 },
      ],
    },
    {
      id: 'qy_market',
      kind: 'store',
      defaultLocationId: 'market',
      widthTiles: 5.6,
      depthTiles: 4.2,
      wallHeight: 2.05,
      roofStyle: 'song_gable',
      wallMaterial: 'wall_plaster',
      roofMaterial: 'roof_accent',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      hasPorchLanterns: true,
      hasAwning: true,
      awningColors: ['#b94a3b', '#f2e4c9'],
      furniture: [
        { kind: 'counter', nx: 0, nz: -0.26 },
        { kind: 'crate', nx: -0.32, nz: 0.18 },
        { kind: 'crate', nx: 0.32, nz: 0.18 },
      ],
    },
    {
      id: 'qy_cottage',
      kind: 'cottage',
      defaultLocationId: 'farmhouse',
      widthTiles: 4.8,
      depthTiles: 4.0,
      wallHeight: 1.9,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_plaster',
      roofMaterial: 'roof_thatch',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      hasChimney: true,
      furniture: [
        { kind: 'bed', nx: -0.28, nz: -0.24 },
        { kind: 'table', nx: 0.22, nz: 0.14 },
        { kind: 'rug', nx: 0.04, nz: 0.08 },
      ],
    },
    {
      id: 'qy_inn',
      kind: 'inn',
      defaultLocationId: 'inn',
      widthTiles: 5.6,
      depthTiles: 4.4,
      wallHeight: 2.25,
      roofStyle: 'song_gable',
      wallMaterial: 'wall_plaster',
      roofMaterial: 'roof_primary',
      floorMaterial: 'floor_wood',
      windowCols: 3,
      hasPorchLanterns: true,
      furniture: [
        { kind: 'bed', nx: -0.32, nz: -0.26 },
        { kind: 'bed', nx: 0.32, nz: -0.26 },
        { kind: 'table', nx: 0, nz: 0.16 },
      ],
    },
  ],
}

export const MISTBROOK_SKIN: ThemeSkinDef = {
  id: 'mistbrook',
  defaultTopology: 'river_valley',
  foliageStyle: 'autumn_oak',
  mainRoadMaterial: 'road_dirt',
  palette: {
    grassBase: '#8c8f4b',
    grassLight: '#a9a75c',
    grassDark: '#6e733b',
    flowerA: '#f2b852',
    flowerB: '#d96941',
    roadStoneA: '#aba598',
    roadStoneB: '#8f897b',
    roadGrout: '#635d52',
    roadDirtA: '#c69f6d',
    roadDirtB: '#a67f50',
    waterDeep: '#24778c',
    waterMid: '#379eb3',
    waterFoam: '#c8f1f5',
    bankEarth: '#8b6f4e',
    wallPlasterA: '#ede0c6',
    wallPlasterB: '#d8c5a3',
    timberDark: '#4f331d',
    timberMid: '#7d5230',
    stoneWallA: '#968f84',
    stoneWallB: '#777067',
    roofPrimaryA: '#a64d3b',
    roofPrimaryB: '#7d3629',
    roofSecondaryA: '#566473',
    roofSecondaryB: '#3d4854',
    roofAccentA: '#5b7852',
    roofAccentB: '#42593c',
    roofThatchA: '#d4a957',
    roofThatchB: '#b0863a',
    foliageA: '#d4822e',
    foliageB: '#a85323',
    foliageHighlight: '#f0b84b',
    trunkColor: '#543824',
    windowGlow: '#ffd06b',
    lanternGlow: '#ffa542',
    fogDay: '#dfd2b8',
    fogDusk: '#d4875e',
    fogNight: '#12182b',
    skyDay: '#c7b89c',
    skyDusk: '#b5694e',
    skyNight: '#0d1222',
  },
  blueprints: [
    {
      id: 'mb_tavern',
      kind: 'inn',
      defaultLocationId: 'tavern',
      widthTiles: 6.4,
      depthTiles: 4.8,
      wallHeight: 2.35,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_timber',
      roofMaterial: 'roof_primary',
      floorMaterial: 'floor_wood',
      windowCols: 3,
      hasChimney: true,
      hasPorchLanterns: true,
      furniture: [
        { kind: 'counter', nx: 0, nz: -0.3 },
        { kind: 'table', nx: -0.26, nz: 0.16 },
        { kind: 'table', nx: 0.26, nz: 0.16 },
        { kind: 'rug', nx: 0, nz: 0.08 },
      ],
    },
    {
      id: 'mb_smithy',
      kind: 'smithy',
      defaultLocationId: 'smithy',
      widthTiles: 5.4,
      depthTiles: 4.2,
      wallHeight: 2.05,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_stone',
      roofMaterial: 'roof_secondary',
      floorMaterial: 'floor_stone',
      windowCols: 2,
      hasChimney: true,
      furniture: [
        { kind: 'forge', nx: 0.28, nz: -0.28 },
        { kind: 'anvil', nx: 0, nz: 0.08 },
        { kind: 'crate', nx: -0.32, nz: 0.18 },
      ],
    },
    {
      id: 'mb_store',
      kind: 'store',
      defaultLocationId: 'market',
      widthTiles: 5.6,
      depthTiles: 4.4,
      wallHeight: 2.1,
      roofStyle: 'hipped',
      wallMaterial: 'wall_timber',
      roofMaterial: 'roof_accent',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      hasPorchLanterns: true,
      hasAwning: true,
      awningColors: ['#c24a38', '#f5ebd6'],
      furniture: [
        { kind: 'counter', nx: 0, nz: -0.26 },
        { kind: 'crate', nx: -0.32, nz: 0.16 },
        { kind: 'crate', nx: 0.32, nz: 0.16 },
      ],
    },
    {
      id: 'mb_farmhouse',
      kind: 'cottage',
      defaultLocationId: 'farmhouse',
      widthTiles: 5.2,
      depthTiles: 4.2,
      wallHeight: 2.0,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_timber',
      roofMaterial: 'roof_thatch',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      hasChimney: true,
      furniture: [
        { kind: 'bed', nx: -0.28, nz: -0.24 },
        { kind: 'table', nx: 0.24, nz: 0.12 },
        { kind: 'rug', nx: 0, nz: 0.08 },
      ],
    },
    {
      id: 'mb_archive',
      kind: 'archive',
      defaultLocationId: 'archive',
      widthTiles: 5.6,
      depthTiles: 4.4,
      wallHeight: 2.25,
      roofStyle: 'hipped',
      wallMaterial: 'wall_stone',
      roofMaterial: 'roof_secondary',
      floorMaterial: 'floor_wood',
      windowCols: 3,
      hasPorchLanterns: true,
      furniture: [
        { kind: 'bookshelf', nx: -0.3, nz: -0.3 },
        { kind: 'bookshelf', nx: 0.3, nz: -0.3 },
        { kind: 'table', nx: 0, nz: 0.08 },
      ],
    },
    {
      id: 'mb_cottage_east',
      kind: 'cottage',
      defaultLocationId: 'cottage',
      widthTiles: 4.8,
      depthTiles: 4.0,
      wallHeight: 1.95,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_timber',
      roofMaterial: 'roof_primary',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      hasChimney: true,
      furniture: [
        { kind: 'bed', nx: -0.28, nz: -0.24 },
        { kind: 'table', nx: 0.22, nz: 0.16 },
      ],
    },
  ],
}

export const SNOW_VILLAGE_SKIN: ThemeSkinDef = {
  id: 'snow_village',
  defaultTopology: 'snow_hollow',
  foliageStyle: 'snow_spruce',
  hasSnow: true,
  mainRoadMaterial: 'road_stone',
  palette: {
    grassBase: '#dce6ef',
    grassLight: '#eef5fb',
    grassDark: '#b9cadb',
    flowerA: '#9db8cf',
    flowerB: '#c8dce8',
    roadStoneA: '#8b99a8',
    roadStoneB: '#738191',
    roadGrout: '#505c6b',
    roadDirtA: '#9da9b5',
    roadDirtB: '#7d8996',
    waterDeep: '#1f4f6e',
    waterMid: '#37769c',
    waterFoam: '#d9f2ff',
    bankEarth: '#6f7e8f',
    wallPlasterA: '#dfd8cc',
    wallPlasterB: '#c7beb0',
    timberDark: '#3d281a',
    timberMid: '#63432c',
    stoneWallA: '#7a8591',
    stoneWallB: '#5c6673',
    roofPrimaryA: '#eef4fa',
    roofPrimaryB: '#cbd9e6',
    roofSecondaryA: '#dce7f2',
    roofSecondaryB: '#b4c6d9',
    roofAccentA: '#e3ecf5',
    roofAccentB: '#bacbde',
    roofThatchA: '#d9e3ed',
    roofThatchB: '#b5c3d1',
    foliageA: '#2d5949',
    foliageB: '#1e3f35',
    foliageHighlight: '#dce9f2',
    trunkColor: '#452d1d',
    windowGlow: '#ffcb6b',
    lanternGlow: '#ff9e3d',
    fogDay: '#c7d9ea',
    fogDusk: '#997c9c',
    fogNight: '#0d1629',
    skyDay: '#a4c0db',
    skyDusk: '#7b5f80',
    skyNight: '#091121',
  },
  blueprints: [
    {
      id: 'sv_council',
      kind: 'archive',
      defaultLocationId: 'council_hall',
      widthTiles: 6.4,
      depthTiles: 4.8,
      wallHeight: 2.55,
      roofStyle: 'hipped',
      wallMaterial: 'wall_stone',
      roofMaterial: 'roof_primary',
      floorMaterial: 'floor_wood',
      windowCols: 3,
      hasChimney: true,
      hasPorchLanterns: true,
      furniture: [
        { kind: 'table', nx: 0, nz: 0 },
        { kind: 'bookshelf', nx: -0.34, nz: -0.32 },
        { kind: 'bookshelf', nx: 0.34, nz: -0.32 },
        { kind: 'rug', nx: 0, nz: 0.04 },
      ],
    },
    {
      id: 'sv_tavern',
      kind: 'inn',
      defaultLocationId: 'tavern',
      widthTiles: 5.8,
      depthTiles: 4.4,
      wallHeight: 2.2,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_timber',
      roofMaterial: 'roof_secondary',
      floorMaterial: 'floor_wood',
      windowCols: 3,
      hasChimney: true,
      hasPorchLanterns: true,
      furniture: [
        { kind: 'counter', nx: 0, nz: -0.3 },
        { kind: 'table', nx: -0.25, nz: 0.16 },
        { kind: 'table', nx: 0.25, nz: 0.16 },
      ],
    },
    {
      id: 'sv_cabin_1',
      kind: 'cottage',
      defaultLocationId: 'cabin_north',
      widthTiles: 4.8,
      depthTiles: 4.0,
      wallHeight: 1.95,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_timber',
      roofMaterial: 'roof_primary',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      hasChimney: true,
      furniture: [
        { kind: 'bed', nx: -0.28, nz: -0.24 },
        { kind: 'table', nx: 0.24, nz: 0.14 },
      ],
    },
    {
      id: 'sv_cabin_2',
      kind: 'cottage',
      defaultLocationId: 'cabin_east',
      widthTiles: 4.8,
      depthTiles: 4.0,
      wallHeight: 1.95,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_timber',
      roofMaterial: 'roof_accent',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      hasChimney: true,
      furniture: [
        { kind: 'bed', nx: 0.28, nz: -0.24 },
        { kind: 'table', nx: -0.22, nz: 0.14 },
      ],
    },
    {
      id: 'sv_smithy',
      kind: 'smithy',
      defaultLocationId: 'smithy',
      widthTiles: 5.2,
      depthTiles: 4.2,
      wallHeight: 2.05,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_stone',
      roofMaterial: 'roof_secondary',
      floorMaterial: 'floor_stone',
      windowCols: 2,
      hasChimney: true,
      furniture: [
        { kind: 'forge', nx: 0.26, nz: -0.26 },
        { kind: 'anvil', nx: 0, nz: 0.08 },
      ],
    },
    {
      id: 'sv_cabin_3',
      kind: 'cottage',
      defaultLocationId: 'cabin_west',
      widthTiles: 4.8,
      depthTiles: 4.0,
      wallHeight: 1.95,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_timber',
      roofMaterial: 'roof_primary',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      hasChimney: true,
      furniture: [
        { kind: 'bed', nx: -0.26, nz: -0.24 },
        { kind: 'rug', nx: 0.04, nz: 0.08 },
      ],
    },
  ],
}

export const TROPICAL_ISLAND_SKIN: ThemeSkinDef = {
  id: 'tropical_island',
  defaultTopology: 'island_ring',
  foliageStyle: 'tropical_palm',
  hasBeachSand: true,
  mainRoadMaterial: 'road_dirt',
  palette: {
    grassBase: '#5d964b',
    grassLight: '#7ab55e',
    grassDark: '#417337',
    flowerA: '#ffdf6b',
    flowerB: '#ff7b66',
    roadStoneA: '#d9c598',
    roadStoneB: '#c4ad7e',
    roadGrout: '#968058',
    roadDirtA: '#dec48c',
    roadDirtB: '#c4a66c',
    waterDeep: '#126e8a',
    waterMid: '#249db8',
    waterFoam: '#d9fbff',
    bankEarth: '#e6cf98',
    wallPlasterA: '#d9c49e',
    wallPlasterB: '#bfa67d',
    timberDark: '#593c23',
    timberMid: '#8a6139',
    stoneWallA: '#9e9788',
    stoneWallB: '#7d776a',
    roofPrimaryA: '#d9ae5b',
    roofPrimaryB: '#b58a3c',
    roofSecondaryA: '#b86246',
    roofSecondaryB: '#8f4730',
    roofAccentA: '#4e857a',
    roofAccentB: '#37635a',
    roofThatchA: '#e0ba67',
    roofThatchB: '#ba9243',
    foliageA: '#3e8c45',
    foliageB: '#286631',
    foliageHighlight: '#7ed162',
    trunkColor: '#7a5435',
    windowGlow: '#ffd470',
    lanternGlow: '#ff9c3b',
    fogDay: '#bce8eb',
    fogDusk: '#e89b6b',
    fogNight: '#0c1c2e',
    skyDay: '#7ecad9',
    skyDusk: '#d47e57',
    skyNight: '#081524',
  },
  blueprints: [
    {
      id: 'ti_watchtower',
      kind: 'archive',
      defaultLocationId: 'summit_camp',
      widthTiles: 5.4,
      depthTiles: 4.4,
      wallHeight: 2.5,
      roofStyle: 'hipped',
      wallMaterial: 'wall_stone',
      roofMaterial: 'roof_secondary',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      hasPorchLanterns: true,
      furniture: [
        { kind: 'table', nx: 0, nz: 0.08 },
        { kind: 'crate', nx: -0.32, nz: -0.24 },
        { kind: 'lantern_stand', nx: 0.32, nz: -0.24 },
      ],
    },
    {
      id: 'ti_hut_north',
      kind: 'cottage',
      defaultLocationId: 'palm_shelter',
      widthTiles: 4.8,
      depthTiles: 4.0,
      wallHeight: 1.9,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_plaster',
      roofMaterial: 'roof_thatch',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      furniture: [
        { kind: 'bed', nx: -0.26, nz: -0.22 },
        { kind: 'crate', nx: 0.28, nz: 0.16 },
      ],
    },
    {
      id: 'ti_supply_hut',
      kind: 'store',
      defaultLocationId: 'wreck_supply',
      widthTiles: 5.2,
      depthTiles: 4.0,
      wallHeight: 1.95,
      roofStyle: 'timber_gable',
      wallMaterial: 'wall_plaster',
      roofMaterial: 'roof_primary',
      floorMaterial: 'floor_wood',
      windowCols: 2,
      hasAwning: true,
      awningColors: ['#c95b3c', '#f5ebd6'],
      furniture: [
        { kind: 'counter', nx: 0, nz: -0.24 },
        { kind: 'crate', nx: -0.3, nz: 0.18 },
        { kind: 'crate', nx: 0.3, nz: 0.18 },
      ],
    },
    {
      id: 'ti_stone_ruin',
      kind: 'smithy',
      defaultLocationId: 'spring_ruin',
      widthTiles: 4.8,
      depthTiles: 4.0,
      wallHeight: 1.95,
      roofStyle: 'hipped',
      wallMaterial: 'wall_stone',
      roofMaterial: 'roof_accent',
      floorMaterial: 'floor_stone',
      windowCols: 2,
      furniture: [
        { kind: 'crate', nx: -0.28, nz: -0.2 },
        { kind: 'table', nx: 0.2, nz: 0.12 },
      ],
    },
  ],
}

export const HD2D_THEME_SKINS: Record<Hd2dThemeId, ThemeSkinDef> = {
  qingyun: QINGYUN_SKIN,
  mistbrook: MISTBROOK_SKIN,
  snow_village: SNOW_VILLAGE_SKIN,
  tropical_island: TROPICAL_ISLAND_SKIN,
}

export const HD2D_PROP_REGISTRY: Record<string, Hd2dPropDef> = {
  campfire: {
    kind: 'campfire',
    widthTiles: 1.1,
    heightTiles: 1.1,
    emitsLight: true,
    lightColor: 0xff9238,
    lightDistance: 8.5,
    walkBlocking: true,
  },
  lantern_post: {
    kind: 'lantern_post',
    widthTiles: 0.65,
    heightTiles: 2.2,
    emitsLight: true,
    lightColor: 0xffc466,
    lightDistance: 9.0,
    walkBlocking: true,
  },
  bench: {
    kind: 'bench',
    widthTiles: 1.4,
    heightTiles: 0.8,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: false,
  },
  stall: {
    kind: 'stall',
    widthTiles: 2.2,
    heightTiles: 2.0,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  noticeboard: {
    kind: 'noticeboard',
    widthTiles: 1.4,
    heightTiles: 1.7,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  stone_well: {
    kind: 'stone_well',
    widthTiles: 1.6,
    heightTiles: 2.0,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  statue: {
    kind: 'statue',
    widthTiles: 1.3,
    heightTiles: 2.5,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  supply_crate: {
    kind: 'supply_crate',
    widthTiles: 1.2,
    heightTiles: 1.0,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  barrel_stack: {
    kind: 'barrel_stack',
    widthTiles: 1.2,
    heightTiles: 1.1,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  camp_tent: {
    kind: 'camp_tent',
    widthTiles: 2.2,
    heightTiles: 1.7,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  signpost: {
    kind: 'signpost',
    widthTiles: 0.8,
    heightTiles: 1.8,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: false,
  },
  flower_bed: {
    kind: 'flower_bed',
    widthTiles: 1.8,
    heightTiles: 0.6,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: false,
  },
  brazier: {
    kind: 'brazier',
    widthTiles: 0.9,
    heightTiles: 1.3,
    emitsLight: true,
    lightColor: 0xff8b2e,
    lightDistance: 9.2,
    walkBlocking: true,
  },
  altar: {
    kind: 'altar',
    widthTiles: 1.7,
    heightTiles: 1.5,
    emitsLight: true,
    lightColor: 0xffe09a,
    lightDistance: 7.5,
    walkBlocking: true,
  },
  drying_rack: {
    kind: 'drying_rack',
    widthTiles: 1.8,
    heightTiles: 1.6,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  wooden_boat: {
    kind: 'wooden_boat',
    widthTiles: 2.6,
    heightTiles: 0.9,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  haystack: {
    kind: 'haystack',
    widthTiles: 1.5,
    heightTiles: 1.3,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  wood_fence: {
    kind: 'wood_fence',
    widthTiles: 2.2,
    heightTiles: 1.0,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
  wind_lantern: {
    kind: 'wind_lantern',
    widthTiles: 0.75,
    heightTiles: 2.5,
    emitsLight: true,
    lightColor: 0xffb357,
    lightDistance: 10.5,
    walkBlocking: true,
  },
  stone_table: {
    kind: 'stone_table',
    widthTiles: 1.7,
    heightTiles: 0.9,
    emitsLight: false,
    lightColor: 0,
    lightDistance: 0,
    walkBlocking: true,
  },
}

/**
 * Resolve any of the 12 universal player-buildable HD-2D 3D building archetypes,
 * automatically matching the active theme's roof language and color palette!
 */
export function resolveCustomBuildingBlueprint(
  buildKind: string,
  skin: ThemeSkinDef,
): BuildingBlueprintDef {
  const k = String(buildKind || 'build_cottage').trim().toLowerCase()
  const baseRoof: RoofStyle =
    skin.id === 'qingyun'
      ? 'song_gable'
      : skin.id === 'tropical_island'
        ? 'thatch_gable'
        : 'timber_gable'

  switch (k) {
    case 'build_tavern':
    case 'tavern':
      return {
        id: 'custom_tavern',
        kind: 'tavern',
        defaultLocationId: 'custom_tavern',
        widthTiles: 6.4,
        depthTiles: 4.8,
        wallHeight: 2.45,
        roofStyle: baseRoof,
        wallMaterial: 'wall_timber',
        roofMaterial: 'roof_primary',
        floorMaterial: 'floor_wood',
        windowCols: 3,
        hasChimney: true,
        hasPorchLanterns: true,
        hasAwning: true,
        awningColors: ['#a63b2f', '#f4e8d1'],
        furniture: [
          { kind: 'counter', nx: 0, nz: -0.32 },
          { kind: 'table', nx: -0.28, nz: 0.14 },
          { kind: 'table', nx: 0.28, nz: 0.14 },
          { kind: 'barrel_stack', nx: 0.36, nz: -0.28 },
          { kind: 'rug', nx: 0, nz: 0.18 },
        ],
      }
    case 'build_smithy':
    case 'smithy':
      return {
        id: 'custom_smithy',
        kind: 'smithy',
        defaultLocationId: 'custom_smithy',
        widthTiles: 5.6,
        depthTiles: 4.4,
        wallHeight: 2.2,
        roofStyle: 'hipped',
        wallMaterial: 'wall_stone',
        roofMaterial: 'roof_accent',
        floorMaterial: 'floor_stone',
        windowCols: 2,
        hasChimney: true,
        hasPorchLanterns: true,
        furniture: [
          { kind: 'forge', nx: -0.28, nz: -0.26 },
          { kind: 'anvil', nx: 0.06, nz: 0.08 },
          { kind: 'weapon_rack', nx: 0.32, nz: -0.26 },
          { kind: 'crate', nx: 0.32, nz: 0.22 },
        ],
      }
    case 'build_archive':
    case 'archive':
      return {
        id: 'custom_archive',
        kind: 'archive',
        defaultLocationId: 'custom_archive',
        widthTiles: 6.0,
        depthTiles: 4.8,
        wallHeight: 2.6,
        roofStyle: skin.id === 'qingyun' ? 'song_gable' : 'hipped',
        wallMaterial: 'wall_plaster',
        roofMaterial: 'roof_secondary',
        floorMaterial: 'floor_wood',
        windowCols: 3,
        hasPorchLanterns: true,
        furniture: [
          { kind: 'bookshelf', nx: -0.34, nz: -0.3 },
          { kind: 'bookshelf', nx: 0.34, nz: -0.3 },
          { kind: 'desk', nx: 0, nz: 0.04 },
          { kind: 'lantern_stand', nx: -0.32, nz: 0.24 },
          { kind: 'rug', nx: 0, nz: 0.1 },
        ],
      }
    case 'build_store':
    case 'store':
      return {
        id: 'custom_store',
        kind: 'store',
        defaultLocationId: 'custom_store',
        widthTiles: 5.6,
        depthTiles: 4.4,
        wallHeight: 2.25,
        roofStyle: baseRoof,
        wallMaterial: 'wall_timber',
        roofMaterial: 'roof_accent',
        floorMaterial: 'floor_wood',
        windowCols: 2,
        hasPorchLanterns: true,
        hasAwning: true,
        awningColors: ['#2e6c5c', '#f5ebd4'],
        furniture: [
          { kind: 'counter', nx: 0, nz: -0.24 },
          { kind: 'crate', nx: -0.32, nz: 0.16 },
          { kind: 'barrel_stack', nx: 0.32, nz: 0.18 },
          { kind: 'bookshelf', nx: -0.32, nz: -0.32 },
        ],
      }
    case 'build_council':
    case 'council':
      return {
        id: 'custom_council',
        kind: 'council',
        defaultLocationId: 'custom_council',
        widthTiles: 7.0,
        depthTiles: 5.2,
        wallHeight: 2.8,
        roofStyle: skin.id === 'qingyun' ? 'song_gable' : 'hipped',
        wallMaterial: 'wall_stone',
        roofMaterial: 'roof_primary',
        floorMaterial: 'floor_stone',
        windowCols: 3,
        hasChimney: true,
        hasPorchLanterns: true,
        furniture: [
          { kind: 'desk', nx: 0, nz: -0.28 },
          { kind: 'table', nx: -0.26, nz: 0.14 },
          { kind: 'table', nx: 0.26, nz: 0.14 },
          { kind: 'rug', nx: 0, nz: 0.08 },
          { kind: 'lantern_stand', nx: -0.36, nz: -0.28 },
          { kind: 'lantern_stand', nx: 0.36, nz: -0.28 },
        ],
      }
    case 'build_watchtower':
    case 'watchtower':
      return {
        id: 'custom_watchtower',
        kind: 'watchtower',
        defaultLocationId: 'custom_watchtower',
        widthTiles: 3.8,
        depthTiles: 3.8,
        wallHeight: 3.6,
        roofStyle: 'spire',
        wallMaterial: 'wall_stone',
        roofMaterial: 'roof_secondary',
        floorMaterial: 'floor_stone',
        windowCols: 1,
        hasPorchLanterns: true,
        furniture: [
          { kind: 'weapon_rack', nx: -0.24, nz: -0.24 },
          { kind: 'crate', nx: 0.24, nz: 0.14 },
          { kind: 'lantern_stand', nx: 0.22, nz: -0.22 },
        ],
      }
    case 'build_apothecary':
    case 'apothecary':
      return {
        id: 'custom_apothecary',
        kind: 'apothecary',
        defaultLocationId: 'custom_apothecary',
        widthTiles: 5.2,
        depthTiles: 4.2,
        wallHeight: 2.25,
        roofStyle: baseRoof,
        wallMaterial: 'wall_plaster',
        roofMaterial: 'roof_secondary',
        floorMaterial: 'floor_wood',
        windowCols: 2,
        hasChimney: true,
        hasPorchLanterns: true,
        hasAwning: true,
        awningColors: ['#4a7856', '#efe5ce'],
        furniture: [
          { kind: 'cauldron', nx: -0.22, nz: -0.14 },
          { kind: 'bookshelf', nx: 0.26, nz: -0.3 },
          { kind: 'desk', nx: 0.22, nz: 0.16 },
          { kind: 'crate', nx: -0.3, nz: 0.22 },
        ],
      }
    case 'build_shrine':
    case 'shrine':
      return {
        id: 'custom_shrine',
        kind: 'shrine',
        defaultLocationId: 'custom_shrine',
        widthTiles: 5.6,
        depthTiles: 4.8,
        wallHeight: 2.7,
        roofStyle: skin.id === 'qingyun' ? 'song_gable' : 'spire',
        wallMaterial: 'wall_plaster',
        roofMaterial: 'roof_primary',
        floorMaterial: 'floor_stone',
        windowCols: 2,
        hasPorchLanterns: true,
        furniture: [
          { kind: 'altar', nx: 0, nz: -0.24 },
          { kind: 'rug', nx: 0, nz: 0.16 },
          { kind: 'lantern_stand', nx: -0.32, nz: -0.22 },
          { kind: 'lantern_stand', nx: 0.32, nz: -0.22 },
        ],
      }
    case 'build_dockhouse':
    case 'dockhouse':
      return {
        id: 'custom_dockhouse',
        kind: 'dockhouse',
        defaultLocationId: 'custom_dockhouse',
        widthTiles: 5.4,
        depthTiles: 4.0,
        wallHeight: 2.1,
        roofStyle: 'timber_gable',
        wallMaterial: 'wall_timber',
        roofMaterial: 'roof_thatch',
        floorMaterial: 'floor_wood',
        windowCols: 2,
        hasPorchLanterns: true,
        furniture: [
          { kind: 'barrel_stack', nx: -0.28, nz: -0.22 },
          { kind: 'crate', nx: 0.26, nz: -0.2 },
          { kind: 'table', nx: 0, nz: 0.18 },
        ],
      }
    case 'build_hut':
    case 'hut':
      return {
        id: 'custom_hut',
        kind: 'hut',
        defaultLocationId: 'custom_hut',
        widthTiles: 4.2,
        depthTiles: 3.6,
        wallHeight: 1.9,
        roofStyle: 'thatch_gable',
        wallMaterial: 'wall_timber',
        roofMaterial: 'roof_thatch',
        floorMaterial: 'floor_wood',
        windowCols: 1,
        furniture: [
          { kind: 'bed', nx: -0.22, nz: -0.18 },
          { kind: 'crate', nx: 0.26, nz: 0.16 },
        ],
      }
    case 'build_gatehouse':
    case 'gatehouse':
      return {
        id: 'custom_gatehouse',
        kind: 'gatehouse',
        defaultLocationId: 'custom_gatehouse',
        widthTiles: 6.2,
        depthTiles: 3.6,
        wallHeight: 2.85,
        roofStyle: 'flat_terrace',
        wallMaterial: 'wall_stone',
        roofMaterial: 'roof_accent',
        floorMaterial: 'floor_stone',
        windowCols: 2,
        hasPorchLanterns: true,
        furniture: [
          { kind: 'weapon_rack', nx: -0.32, nz: -0.18 },
          { kind: 'weapon_rack', nx: 0.32, nz: -0.18 },
          { kind: 'table', nx: 0, nz: 0.1 },
        ],
      }
    case 'build_cottage':
    case 'house':
    default:
      return {
        id: 'custom_cottage',
        kind: 'house',
        defaultLocationId: 'custom_cottage',
        widthTiles: 4.8,
        depthTiles: 4.0,
        wallHeight: 2.15,
        roofStyle: baseRoof,
        wallMaterial: 'wall_plaster',
        roofMaterial: 'roof_secondary',
        floorMaterial: 'floor_wood',
        windowCols: 2,
        hasChimney: true,
        hasPorchLanterns: true,
        furniture: [
          { kind: 'bed', nx: -0.26, nz: -0.22 },
          { kind: 'table', nx: 0.22, nz: 0.14 },
          { kind: 'rug', nx: 0, nz: 0.12 },
        ],
      }
  }
}

export function resolveThemeSkin(themeId: string | undefined): ThemeSkinDef {
  if (themeId === 'qingyun' || themeId === 'bianjing') return HD2D_THEME_SKINS.qingyun
  if (themeId === 'snow_village') return HD2D_THEME_SKINS.snow_village
  if (themeId === 'tropical_island') return HD2D_THEME_SKINS.tropical_island
  return HD2D_THEME_SKINS.mistbrook
}

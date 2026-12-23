import type { TownSaveData } from '../types'
import { tileIndex } from '../worldSeed'

export function isTileBlockedByStructure(town: TownSaveData, tx: number, ty: number): boolean {
  return town.structures.some(
    s => tx >= s.tx && tx < s.tx + s.width && ty >= s.ty && ty < s.ty + s.height,
  )
}

export function isWalkableTile(town: TownSaveData | null, tx: number, ty: number): boolean {
  if (!town) return false
  if (tx < 0 || ty < 0 || tx >= town.width || ty >= town.height) return false
  const kind = town.tiles[tileIndex(tx, ty, town.width)]
  if (kind === 'water') return false
  if (isTileBlockedByStructure(town, tx, ty)) return false
  return true
}

export function canPlaceAtTile(town: TownSaveData | null, tx: number, ty: number): boolean {
  if (!town) return false
  if (tx < 1 || ty < 1 || tx >= town.width - 1 || ty >= town.height - 1) return false
  if (tx === town.playerTx && ty === town.playerTy) return false
  const tile = town.tiles[tileIndex(tx, ty, town.width)]
  if (tile === 'water' || tile === 'bridge') return false
  if (isTileBlockedByStructure(town, tx, ty)) return false
  if (town.crops[`${tx},${ty}`]) return false
  return true
}

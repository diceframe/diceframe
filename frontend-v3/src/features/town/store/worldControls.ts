import type { BookTab, SandboxBrush, ToolId, TownPropKind, TownSaveData } from '../types'
import { townSound } from '../sound'
import { tileIndex } from '../worldSeed'
import type { PendingContractOffer } from './storeTypes'
import { canPlaceAtTile, isWalkableTile } from './worldTiles'

export interface WorldControlsDeps {
  activeTown: () => TownSaveData | null
  activeNpcId: { value: string | null }
  activeBrush: { value: SandboxBrush }
  selectedTool: { value: ToolId }
  buildMode: { value: boolean }
  soundEnabled: { value: boolean }
  bookOpen: { value: boolean }
  activeBookTab: { value: BookTab }
  fishingOpen: { value: boolean }
  mineOpen: { value: boolean }
  pendingContract: { value: PendingContractOffer | null }
  godDirectorOpen: { value: boolean }
  worldIntroOpen: { value: boolean }
  dfImportOpen: { value: boolean }
  diceCheckOpen: { value: boolean }
  worldForgeOpen: { value: boolean }
  aiSetupOpen: { value: boolean }
  endingModalOpen: { value: boolean }
  hd2dPlacementRequest: { value: TownPropKind | '' }
  hd2dPlacementLabel: { value: string }
  dispatchCommand: (command: Record<string, unknown>, tx?: number, ty?: number) => Promise<boolean>
  openDialogue: (npcId: string) => void
  refreshDfBridges: () => Promise<void>
  broadcastLocalMove: (tx: number, ty: number) => void
  getTimeSpeed: () => 0 | 0.5 | 1 | 2
  sleepToNextDay: () => Promise<void>
}

export function createWorldControls(deps: WorldControlsDeps) {
  function setSoundEnabled(next: boolean) {
    deps.soundEnabled.value = next
    townSound.enabled = next
  }

  function openBook(tab: BookTab) {
    townSound.pageFlip()
    deps.activeNpcId.value = null
    deps.activeBookTab.value = tab
    deps.bookOpen.value = true
    if (tab === 'residents' || tab === 'system') {
      void deps.refreshDfBridges()
    }
  }

  function closeOverlays() {
    deps.bookOpen.value = false
    deps.fishingOpen.value = false
    deps.mineOpen.value = false
    deps.activeNpcId.value = null
    deps.pendingContract.value = null
    deps.godDirectorOpen.value = false
    deps.worldIntroOpen.value = false
    deps.dfImportOpen.value = false
    deps.diceCheckOpen.value = false
    deps.worldForgeOpen.value = false
    deps.aiSetupOpen.value = false
    deps.endingModalOpen.value = false
  }

  function selectTool(tool: ToolId) {
    townSound.click()
    deps.selectedTool.value = tool
    deps.buildMode.value = tool.startsWith('build_')
  }

  function toggleBuildMode() {
    townSound.click()
    deps.buildMode.value = !deps.buildMode.value
    if (deps.buildMode.value && !deps.selectedTool.value.startsWith('build_')) {
      deps.selectedTool.value = 'build_fence'
    } else if (!deps.buildMode.value && deps.selectedTool.value.startsWith('build_')) {
      deps.selectedTool.value = 'hoe'
    }
  }

  function getItemQty(itemId: string): number {
    return deps.activeTown()?.inventory.find(i => i.id === itemId)?.quantity ?? 0
  }

  function isWalkable(tx: number, ty: number): boolean {
    return isWalkableTile(deps.activeTown(), tx, ty)
  }

  function setPlayerTile(tx: number, ty: number) {
    const town = deps.activeTown()
    if (!town) return
    if (town.playerTx !== tx || town.playerTy !== ty) {
      town.playerTx = tx
      town.playerTy = ty
      deps.broadcastLocalMove(tx, ty)
    }
  }

  function canPlaceAt(tx: number, ty: number): boolean {
    return canPlaceAtTile(deps.activeTown(), tx, ty)
  }

  function interactTile(tx: number, ty: number) {
    const town = deps.activeTown()
    if (!town) return
    if (town.sandboxEnabled) {
      void deps.dispatchCommand({ type: 'sandbox_brush', tx, ty, brush: deps.activeBrush.value }, tx, ty)
      return
    }
    const npc = town.npcs.find(n => n.tx === tx && n.ty === ty)
    if (npc) {
      deps.openDialogue(npc.id)
      return
    }
    const board = town.structures.find(s => s.kind === 'notice_board' && s.tx === tx && s.ty === ty)
    if (board) {
      openBook('market')
      return
    }
    const mine = town.structures.find(
      s => s.kind === 'mine_entrance' && tx >= s.tx && tx < s.tx + s.width && ty >= s.ty && ty < s.ty + s.height,
    )
    if (mine) {
      townSound.pageFlip()
      deps.mineOpen.value = true
      return
    }
    const tile = town.tiles[tileIndex(tx, ty, town.width)]
    if (tile === 'water' && !deps.selectedTool.value.startsWith('build_')) {
      townSound.water()
      deps.fishingOpen.value = true
      return
    }
    void deps.dispatchCommand({ type: 'interact_tile', tx, ty, tool: deps.selectedTool.value }, tx, ty)
  }

  function advanceMinutes(deltaMinutes: number) {
    const town = deps.activeTown()
    const timeSpeed = deps.getTimeSpeed()
    if (!town || timeSpeed === 0) return
    town.minutesOfDay += deltaMinutes * timeSpeed
    if (town.minutesOfDay >= 1440) {
      void deps.sleepToNextDay()
    }
  }

  function startHd2dPlacement(kind: TownPropKind, customLabel = '') {
    deps.worldForgeOpen.value = false
    deps.hd2dPlacementLabel.value = customLabel.trim()
    deps.hd2dPlacementRequest.value = kind
  }

  return {
    setSoundEnabled,
    openBook,
    closeOverlays,
    selectTool,
    toggleBuildMode,
    getItemQty,
    isWalkable,
    setPlayerTile,
    canPlaceAt,
    interactTile,
    advanceMinutes,
    startHd2dPlacement,
  }
}

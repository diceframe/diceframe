import { computed, reactive, ref, watch, type Ref } from 'vue'
import type { JsonObject, RulesetCombatAction, RulesetGameplayView } from '@/api/types'
import {
  areaOverlay, battleDistance, gridCellKey, gridReachableCells, UNTURNED_AREA_SHAPES,
  type AreaOverlay, type BattleToken, type GridCell, type GridPoint,
} from './battleView'

type CombatView = RulesetGameplayView['combat']

/** The shape fields of a spell the panel may place, straight off the projection. */
export interface PlaceableArea {
  shape: string
  size_ft?: number
}

export interface GridCombatOptions {
  combat: Ref<CombatView | undefined>
  moveAction: Ref<RulesetCombatAction | undefined>
  tokens: Ref<BattleToken[]>
  currentToken: Ref<BattleToken | null>
  isOwnTurn: Ref<boolean>
  /** The area the open spell card would place; null when it cannot be placed. */
  placeable: Ref<PlaceableArea | null>
  selectDockTab: (tab: string) => void
  stage: (payload: JsonObject) => void
  t: (key: string, params?: Record<string, unknown>) => string
  copy: Ref<{ move: string; feet: string }>
}

/**
 * Grid battlefield state for the combat HUD (workplan §6.14 / ROAD PR-5).
 *
 * Owns the staged target cell, the client-side reachability hint and the grid
 * move intent shape. The server stays authoritative: this only prepares a
 * `target_cell` payload and never writes coordinates. Theater logic lives in
 * the panel and is untouched here.
 */
export function useGridCombat(options: GridCombatOptions) {
  const { combat, moveAction, tokens, currentToken, isOwnTurn, placeable: placeableSpell, selectDockTab, stage, t, copy } = options
  const selectedCell = ref<GridCell | null>(null)

  const board = computed(() => (
    combat.value?.position_mode === 'grid' ? combat.value?.board ?? null : null
  ))
  const isGrid = computed(() => Boolean(board.value))
  const cellSize = computed(() => Math.max(1, Number(board.value?.cell_size) || 5))
  const canMove = computed(() => isGrid.value && isOwnTurn.value && Boolean(moveAction.value))
  const reachable = computed<Set<string>>(() => (
    canMove.value && board.value
      ? gridReachableCells(
        board.value, tokens.value,
        String(combat.value?.current_actor_id || ''),
        Number(moveAction.value?.movement_remaining || 0),
      )
      : new Set<string>()
  ))
  const moveCost = computed(() => {
    const cell = selectedCell.value
    const mover = currentToken.value
    if (!cell || !mover || mover.coord.y === undefined) return 0
    return battleDistance(mover.coord, cell, cellSize.value)
  })
  const dockCost = computed(() => `${moveCost.value} ${copy.value.feet}`)
  const moveRangeText = computed(() => (
    `${moveCost.value} ${copy.value.feet} · ${Number(moveAction.value?.movement_remaining || 0)} ${copy.value.feet}`
  ))
  const moveHint = computed(() => t('dndGridMoveHint'))
  const targetCellLabel = computed(() => t('dndGridTargetCell'))

  function cellLabel(cell: GridCell): string {
    return t('dndGridCell', { x: cell.x, y: cell.y })
  }

  function chooseCell(cell: GridCell): void {
    if (!canMove.value || !reachable.value.has(gridCellKey(cell.x, cell.y))) return
    selectedCell.value = cell
    selectDockTab('move')
  }

  function stageMove(): void {
    const cell = selectedCell.value
    if (!cell) return
    stage({
      type: 'move', actor_id: String(moveAction.value?.actor_id || ''),
      target_cell: { x: cell.x, y: cell.y },
    })
  }

  /** Grid move summary, or '' when the payload is a theater distance move. */
  function moveSummary(payload: JsonObject): string {
    const cell = payload.target_cell as GridCell | undefined
    if (!cell) return ''
    return `${copy.value.move} · ${cellLabel(cell)} · ${moveCost.value} ${copy.value.feet}`
  }

  function reset(): void {
    selectedCell.value = null
    // 落点也属于"这一次点选"：换回合时留着它，下一次施法会带着上一轮的地点。
    // 面板只在卡面变化时清（`watch(selectedSpellRef)`），兜不到回合切换。
    clearPlacement()
  }

  /** Drop a staged cell once it is no longer reachable; a legal choice survives. */
  function pruneInvalid(): void {
    if (selectedCell.value && !reachable.value.has(gridCellKey(selectedCell.value.x, selectedCell.value.y))) {
      selectedCell.value = null
    }
  }

  // A new turn (or game) clears the staged cell; a spent budget / moved token
  // prunes it. Mirrors the panel's resetDock / resetSelections behavior.
  watch(() => combat.value?.current_actor_id, () => reset())
  watch(reachable, () => pruneInvalid())

  // ---- where a cast puts its area (S0-GEO4 step 2) ------------------------
  //
  // The same board answers two questions -- "where does this token go" and
  // "where does this fireball land" -- and they are one click apart, so only one
  // of them may be armed at a time (§6: 点选与移动打架).
  const placingOrigin = ref(false)
  const originPoint = ref<GridPoint | null>(null)

  /** The area this card may place, or null: a board, my turn, an un-turned shape. */
  const placeable = computed(() => {
    const area = placeableSpell.value
    if (!area || !isGrid.value || !isOwnTurn.value) return null
    return UNTURNED_AREA_SHAPES.has(area.shape) ? area : null
  })
  const canPlace = computed(() => Boolean(placeable.value))
  const placementArmed = computed(() => placingOrigin.value && canPlace.value)
  /** The template to draw, in cells. Never a membership answer. */
  const overlay = computed<AreaOverlay | null>(() => {
    const area = placeable.value
    const point = originPoint.value
    if (!area || !point) return null
    return areaOverlay(area.shape, Number(area.size_ft || 0), point, cellSize.value)
  })

  function beginPlacement(): void {
    if (!canPlace.value) return
    placingOrigin.value = true
    // 一格只能表达一件事：进入落点就放下移动的目的地。
    selectedCell.value = null
  }

  function clearPlacement(): void {
    placingOrigin.value = false
    originPoint.value = null
  }

  /**
   * Take a point from the board.
   *
   * G4-3: any point is legal, and the two the player can actually mean are the
   * cell centre (`.5`, default) and the grid intersection (`.0`, Shift). The
   * board hands over the cell; the offset is a placement rule, so it lives here.
   */
  function chooseOrigin(cell: GridCell, atIntersection = false): void {
    if (!placementArmed.value) return
    originPoint.value = atIntersection
      ? { x: cell.x, y: cell.y }
      : { x: cell.x + 0.5, y: cell.y + 0.5 }
    placingOrigin.value = false
  }

  watch(placeable, (area) => { if (!area) clearPlacement() })

  return reactive({
    selectedCell, board, isGrid, cellSize, canMove, reachable, moveCost,
    dockCost, moveRangeText, moveHint, targetCellLabel,
    cellLabel, chooseCell, stageMove, moveSummary, reset, pruneInvalid,
    placingOrigin, originPoint, placeable, canPlace, placementArmed, overlay,
    beginPlacement, clearPlacement, chooseOrigin,
  })
}

export type GridCombat = ReturnType<typeof useGridCombat>
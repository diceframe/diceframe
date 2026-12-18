import { computed, reactive, ref, watch, type Ref } from 'vue'
import type { JsonObject, RulesetCombatAction, RulesetGameplayView, RulesetRangeScope } from '@/api/types'
import {
  areaOverlay, gridCellKey, gridReachableCells, movePriceFt, tokenAnchor,
  turnedApex, UNTURNED_AREA_SHAPES,
  type AreaOverlay, type BattleToken, type DiagonalRule, type GridCell, type GridPoint,
} from './battleView'
import { aimDegrees } from './spellAim'

type CombatView = RulesetGameplayView['combat']

/** The shape fields of a spell the panel may place, straight off the projection. */
export interface PlaceableArea {
  shape: string
  size_ft?: number
  length_ft?: number
  width_ft?: number
  origin_mode?: string
  /**
   * `'angle'` = the click picks a facing (cone, line, face-origin cube); the
   * source stays on the caster. `'point'` = the click picks where the area
   * lands. Server projection (`apex.needs_direction`), never inferred here.
   */
  area_aim?: 'point' | 'angle'
  /** Server range projection (S0-GEO14): cells the click may land on. */
  range_scope?: RulesetRangeScope | null
  range_kind?: string
}

export interface GridCombatOptions {
  combat: Ref<CombatView | undefined>
  moveAction: Ref<RulesetCombatAction | undefined>
  tokens: Ref<BattleToken[]>
  currentToken: Ref<BattleToken | null>
  /** Token whose space a cast starts from (S0-F42 borrowed origin); null = caster. */
  originToken?: Ref<BattleToken | null>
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
  /**
   * The diagonal rule and the turn's diagonal count, both read off the move
   * action: the server quotes them with the budget they price, so the hint and
   * the gate cannot disagree.
   */
  const diagonalRule = computed<DiagonalRule>(() => ({
    mode: String(moveAction.value?.diagonal_mode || 'flat'),
    steps: Math.max(0, Number(moveAction.value?.diagonal_steps) || 0),
  }))
  const reachable = computed<Set<string>>(() => {
    if (!canMove.value || !board.value) return new Set<string>()
    // S0-GEO13: the server's set is the click gate whenever it is present,
    // including an empty set when mud or fear leaves no legal step.
    const fromServer = combat.value?.reachable
    if (fromServer) {
      return new Set(Object.keys(fromServer.cells))
    }
    // Fallback only while the server sends nothing (theater-era payloads, or a
    // grid runtime that does not project the set yet).
    return gridReachableCells(
      board.value, tokens.value,
      String(combat.value?.current_actor_id || ''),
      Number(moveAction.value?.movement_remaining || 0),
      diagonalRule.value,
    )
  })
  const moveCost = computed(() => {
    const cell = selectedCell.value
    const mover = currentToken.value
    if (!cell || !mover || mover.coord.y === undefined) return 0
    const serverCost = combat.value?.reachable?.cells?.[gridCellKey(cell.x, cell.y)]
    if (typeof serverCost === 'number') return serverCost
    return movePriceFt(mover.coord, cell, cellSize.value, diagonalRule.value)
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

  /**
   * The creature a turned area opens from: the borrowed origin token when one
   * is selected (S0-F42), otherwise the caster's own (S0-GEO5).
   */
  const aimToken = computed(() => options.originToken?.value || currentToken.value)
  /**
   * Where the turn of a turned area is measured from: that token's footprint
   * centre. `null` in theater, where there is no coordinate to measure from.
   */
  const aimFrom = computed<GridPoint | null>(() => tokenAnchor(aimToken.value))

  /**
   * The area this card may place, or null: a board, my turn, and a shape the
   * panel can point at. A turned shape (cone / line / face-origin cube) needs a
   * source token, because the template starts there.
   */
  const placeable = computed(() => {
    const area = placeableSpell.value
    if (!area || !isGrid.value || !isOwnTurn.value) return null
    if (area.area_aim === 'angle') return aimFrom.value ? area : null
    return UNTURNED_AREA_SHAPES.has(area.shape) ? area : null
  })
  const canPlace = computed(() => Boolean(placeable.value))
  // Only string cell keys reach the grid layer; a one-dimensional int slice
  // belongs to the capability dock, not to the board.
  const rangeCells = computed<Set<string> | null>(() => {
    const scope = placeable.value?.range_scope
    if (!scope || scope.kind !== 'cells' || !Array.isArray(scope.cells)) return null
    if (!scope.cells.every(cell => typeof cell === 'string')) return null
    return new Set(scope.cells.map(String))
  })
  const rangeGates = computed(() => (
    canPlace.value && placeable.value?.area_aim !== 'angle' && rangeCells.value !== null
  ))
  const placementArmed = computed(() => placingOrigin.value && canPlace.value)
  /** The template to draw, in cells. Never a membership answer. */
  const overlay = computed<AreaOverlay | null>(() => {
    const area = placeable.value
    const point = originPoint.value
    const from = aimFrom.value
    if (!area || !point) return null
    if (area.area_aim === 'angle') {
      if (!from) return null
      // 点下的那一格是**朝向**：角度从施法者锚点量到它。
      const aim = {
        degrees: aimDegrees(from, point),
        originMode: area.origin_mode,
        lengthFt: Number(area.length_ft || 0),
        widthFt: Number(area.width_ft || 0),
      }
      // 顶点不是格心：服务端从 footprint 的边中点/角里挑一个不自伤的（S0-GEO6），
      // 覆盖层必须画在同一个点上，否则"预览会打到谁"和实际结算差半格。
      const apex = turnedApex(
        aimToken.value, area.shape, Number(area.size_ft || 0), cellSize.value, aim,
      )
      if (!apex) return null
      return areaOverlay(
        area.shape, Number(area.size_ft || 0), apex, cellSize.value, aim,
      )
    }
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
    if (rangeGates.value && !rangeCells.value?.has(gridCellKey(cell.x, cell.y))) return
    originPoint.value = atIntersection
      ? { x: cell.x, y: cell.y }
      : { x: cell.x + 0.5, y: cell.y + 0.5 }
    placingOrigin.value = false
  }

  watch(placeable, (area) => { if (!area) clearPlacement() })

  return reactive({
    selectedCell, board, isGrid, cellSize, canMove, reachable, moveCost, diagonalRule,
    dockCost, moveRangeText, moveHint, targetCellLabel,
    cellLabel, chooseCell, stageMove, moveSummary, reset, pruneInvalid,
    placingOrigin, originPoint, placeable, canPlace, placementArmed, overlay, aimFrom, rangeCells, rangeGates,
    beginPlacement, clearPlacement, chooseOrigin,
  })
}

export type GridCombat = ReturnType<typeof useGridCombat>
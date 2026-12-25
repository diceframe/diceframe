import { computed, reactive, ref, watch, type Ref } from 'vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { RulesetCombatAction, RulesetCombatState, RulesetRangeScope } from '@/features/rulesets/contracts/playContract'
import {
  areaOverlay,
  gridCellKey,
  movePriceFt,
  tokenAnchor,
  turnedApex,
  UNTURNED_AREA_SHAPES,
  type AreaOverlay,
  type BattleToken,
  type DiagonalRule,
  type GridCell,
  type GridPoint,
} from './battleView'
import { aimDegrees } from './spellAim'
import type { TeleportCast } from './useTeleportCast'

export interface PlaceableArea {
  shape: string
  size_ft?: number
  length_ft?: number
  width_ft?: number
  origin_mode?: string
  area_aim?: 'point' | 'angle'
  range_scope?: RulesetRangeScope | null
  range_kind?: string
  /** LA-S3: a legendary displacement landing picks one cell, not an area. */
  cell_only?: boolean
  /** LA-S3: the legendary actor this placement originates from (angle aim). */
  actor_id?: string
}

export interface GridCombatOptions {
  combat: Ref<RulesetCombatState | null | undefined>
  moveAction: Ref<RulesetCombatAction | null | undefined>
  tokens: Ref<BattleToken[]>
  currentToken: Ref<BattleToken | null>
  originToken?: Ref<BattleToken | null>
  isOwnTurn: Ref<boolean>
  placeable: Ref<PlaceableArea | null>
  /** Teleport card state (S0-MV S3-FE): board clicks and range overlay follow it. */
  teleport?: TeleportCast
  selectDockTab: (tab: string) => void
  stage: (payload: JsonRecord) => void
  t: (key: string, params?: Record<string, unknown>) => string
}

export function useGridCombat(options: GridCombatOptions) {
  const {
    combat,
    moveAction,
    currentToken,
    isOwnTurn,
    placeable: placeableSpell,
    selectDockTab,
    stage,
    t,
  } = options
  const selectedCell = ref<GridCell | null>(null)

  const board = computed(() => (
    combat.value?.position_mode === 'grid' ? combat.value?.board ?? null : null
  ))
  const isGrid = computed(() => Boolean(board.value))
  const cellSize = computed(() => Math.max(1, Number(board.value?.cell_size) || 5))
  const canMove = computed(() => isGrid.value && isOwnTurn.value && Boolean(moveAction.value))

  const diagonalRule = computed<DiagonalRule>(() => ({
    mode: String(moveAction.value?.diagonal_mode || 'flat'),
    steps: Math.max(0, Number(moveAction.value?.diagonal_steps) || 0),
  }))

  const reachable = computed<Set<string>>(() => {
    if (!canMove.value || !board.value) return new Set<string>()
    // Server-authoritative click gate (S0-GEO13): never approximate locally.
    const cells = combat.value?.reachable?.cells
    return cells ? new Set(Object.keys(cells)) : new Set<string>()
  })

  const moveCost = computed(() => {
    const cell = selectedCell.value
    const mover = currentToken.value
    if (!cell || !mover || mover.coord.y === undefined) return 0
    const serverCost = combat.value?.reachable?.cells?.[gridCellKey(cell.x, cell.y)]
    if (typeof serverCost === 'number') return serverCost
    return movePriceFt(mover.coord, cell, cellSize.value, diagonalRule.value)
  })

  const feetUnit = computed(() => t('combatFeetUnit'))
  const dockCost = computed(() => `${moveCost.value} ${feetUnit.value}`)
  const moveRangeText = computed(() => (
    `${moveCost.value} ${feetUnit.value} · ${Number(moveAction.value?.movement_remaining || 0)} ${feetUnit.value}`
  ))
  const moveHint = computed(() => t('combatGridMoveHint'))
  const targetCellLabel = computed(() => t('combatGridTargetCell'))

  function cellLabel(cell: GridCell): string {
    return t('combatGridCellCoord', { x: cell.x, y: cell.y })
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
      type: 'move',
      actor_id: String(moveAction.value?.actor_id || ''),
      target_cell: { x: cell.x, y: cell.y },
    })
  }

  function moveSummary(payload: JsonRecord): string {
    const cell = payload.target_cell as GridCell | undefined
    if (!cell) return ''
    return `${t('combatMoveBtn')} · ${cellLabel(cell)} · ${moveCost.value} ${feetUnit.value}`
  }

  const placingOrigin = ref(false)
  const originPoint = ref<GridPoint | null>(null)

  const aimToken = computed(() => options.originToken?.value || currentToken.value)
  const aimFrom = computed<GridPoint | null>(() => tokenAnchor(aimToken.value))

  const placeable = computed(() => {
    const area = placeableSpell.value
    if (!area || !isGrid.value || !isOwnTurn.value) return null
    if (area.cell_only) return area
    if (area.area_aim === 'angle') return aimFrom.value ? area : null
    return UNTURNED_AREA_SHAPES.has(area.shape) ? area : null
  })
  const canPlace = computed(() => Boolean(placeable.value))

  const rangeCells = computed<Set<string> | null>(() => {
    if (
      options.teleport?.isTeleport
      || options.teleport?.isSummon
      || options.teleport?.isConstruct
    ) return options.teleport.rangeCells
    const scope = placeable.value?.range_scope
    if (!scope || scope.kind !== 'cells' || !Array.isArray(scope.cells)) return null
    if (!scope.cells.every(cell => typeof cell === 'string')) return null
    return new Set(scope.cells.map(String))
  })
  const teleportCells = computed(() => {
    const placement = options.teleport
    if (!placement?.isTeleport && !placement?.isSummon && !placement?.isConstruct) return null
    return placement.isTeleport
      ? { caster: placement.usableCell, companions: placement.usablePassengers }
      : { caster: placement.usableCell, companions: [] }
  })
  const rangeGates = computed(() => (
    canPlace.value && placeable.value?.area_aim !== 'angle' && rangeCells.value !== null
  ))
  const placementArmed = computed(() => placingOrigin.value && canPlace.value)

  const overlay = computed<AreaOverlay | null>(() => {
    const area = placeable.value
    const point = originPoint.value
    const from = aimFrom.value
    if (!area || !point || area.cell_only) return null
    if (area.area_aim === 'angle') {
      if (!from) return null
      const aim = {
        degrees: aimDegrees(from, point),
        originMode: area.origin_mode,
        lengthFt: Number(area.length_ft || 0),
        widthFt: Number(area.width_ft || 0),
      }
      const apex = turnedApex(
        aimToken.value,
        area.shape,
        Number(area.size_ft || 0),
        cellSize.value,
        aim,
      )
      if (!apex) return null
      return areaOverlay(area.shape, Number(area.size_ft || 0), apex, cellSize.value, aim)
    }
    return areaOverlay(area.shape, Number(area.size_ft || 0), point, cellSize.value)
  })

  function beginPlacement(): void {
    if (!canPlace.value) return
    placingOrigin.value = true
    selectedCell.value = null
  }

  function clearPlacement(): void {
    placingOrigin.value = false
    originPoint.value = null
  }

  function chooseOrigin(cell: GridCell, atIntersection = false): void {
    if (options.teleport?.pick(cell)) return
    if (!placementArmed.value) return
    if (rangeGates.value && !rangeCells.value?.has(gridCellKey(cell.x, cell.y))) return
    originPoint.value = atIntersection
      ? { x: cell.x, y: cell.y }
      : { x: cell.x + 0.5, y: cell.y + 0.5 }
    placingOrigin.value = false
  }

  function reset(): void {
    selectedCell.value = null
    clearPlacement()
    options.teleport?.reset()
  }

  function pruneInvalid(): void {
    if (selectedCell.value && !reachable.value.has(gridCellKey(selectedCell.value.x, selectedCell.value.y))) {
      selectedCell.value = null
    }
  }

  watch(() => combat.value?.current_actor_id, () => reset())
  watch(reachable, () => pruneInvalid())
  watch(placeable, (area) => {
    if (!area) clearPlacement()
  })

  return reactive({
    selectedCell,
    board,
    isGrid,
    cellSize,
    canMove,
    reachable,
    moveCost,
    diagonalRule,
    dockCost,
    moveRangeText,
    moveHint,
    targetCellLabel,
    cellLabel,
    chooseCell,
    stageMove,
    moveSummary,
    reset,
    pruneInvalid,
    placingOrigin,
    originPoint,
    placeable,
    canPlace,
    placementArmed,
    overlay,
    aimFrom,
    rangeCells,
    rangeGates,
    teleportCells,
    beginPlacement,
    clearPlacement,
    chooseOrigin,
  })
}

export type GridCombat = ReturnType<typeof useGridCombat>

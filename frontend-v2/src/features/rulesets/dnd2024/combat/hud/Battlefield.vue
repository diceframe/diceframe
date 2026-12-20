<script setup lang="ts">
import { computed } from 'vue'
import BattlefieldLine from './BattlefieldLine.vue'
import BattleTokenCard from './BattleToken.vue'
import GridBoard from './GridBoard.vue'
import { battlefieldLayoutFor, type BattleToken, type GridCell, type PlacementState } from './battleView'
import type { GridCombat } from './useGridCombat'
import type { Floater } from './feedback'
import type { BattlefieldLabels } from './labels'

/**
 * Picks the layout for the server's `position_mode`. Each layout takes the same
 * props, so a new axis is one new component plus one entry in battleView.ts.
 * A grid board only renders when the server declares `grid` AND supplies a real
 * board; otherwise the roster shows who is present without inventing geometry.
 */
const props = defineProps<{
  gameKey?: string
  positionMode?: string
  tokens: BattleToken[]
  movementRemaining: number
  targetId: string
  selectableIds: string[]
  selectedDestination: number | null
  canReach: (x: number) => boolean
  labels: BattlefieldLabels
  floaters?: Floater[]
  grid?: GridCombat
  moveActive?: boolean
  /** Server-named ids the dry-run says this cast would touch (S0-GEO4 step 3). */
  previewAffected?: string[]
  /** Range-cells override (teleport card); `undefined` keeps `grid.rangeCells`. */
  rangeCells?: Set<string> | null
  /** Teleport destination/companion marks and picker (S0-MV S3-FE). */
  teleportCells?: {
    caster?: GridCell | null
    companions?: Array<{ actorId: string; cell: GridCell | null }>
  } | null
}>()
const emit = defineEmits<{
  selectToken: [id: string]
  choosePosition: [x: number]
  chooseCell: [cell: { x: number; y: number }]
  pickCell: [cell: { x: number; y: number }, atIntersection: boolean]
}>()

const layout = computed(() => battlefieldLayoutFor(props.positionMode))
const showGrid = computed(() => layout.value === 'grid' && Boolean(props.grid?.board))
const boardRangeCells = computed(() => (
  props.rangeCells === undefined ? props.grid?.rangeCells : props.rangeCells
))
// The layer outlives the picker: once a point is chosen the template stays up
// so the player can see what they aimed at while they confirm.
const placement = computed<PlacementState | null>(() => {
  const grid = props.grid
  if (!grid || (!grid.placementArmed && !grid.originPoint)) return null
  return { armed: grid.placementArmed, origin: grid.originPoint, overlay: grid.overlay }
})
</script>

<template>
  <GridBoard
    v-if="showGrid && grid"
    :game-key="gameKey"
    :board="grid.board!"
    :tokens="tokens"
    :movement-remaining="movementRemaining"
    :target-id="targetId"
    :selectable-ids="selectableIds"
    :selected-cell="moveActive ? grid.selectedCell : null"
    :reachable="grid.reachable"
    :can-move="grid.canMove"
    :range-cells="boardRangeCells"
    :range-gates="grid.rangeGates"
    :teleport-cells="teleportCells"
    :labels="labels"
    :floaters="floaters"
    :placement="placement"
    :preview-affected="previewAffected"
    :diagonal="grid.diagonalRule"
    @select-token="emit('selectToken', $event)"
    @choose-cell="emit('chooseCell', $event)"
    @pick-cell="(cell, atIntersection) => emit('pickCell', cell, atIntersection)"
  />
  <BattlefieldLine
    v-else-if="layout === 'line'"
    :tokens="tokens"
    :movement-remaining="movementRemaining"
    :target-id="targetId"
    :selectable-ids="selectableIds"
    :selected-destination="selectedDestination"
    :can-reach="canReach"
    :labels="labels"
    :floaters="floaters"
    @select-token="emit('selectToken', $event)"
    @choose-position="emit('choosePosition', $event)"
  />
  <!-- Unknown mode, or grid without a board: show who is present, no fake map. -->
  <div v-else class="battlefield-roster" data-testid="battlefield-roster">
    <BattleTokenCard
      v-for="token in tokens"
      :key="token.id"
      :token="token"
      :floaters="(floaters || []).filter(item => item.targetId === token.id)"
      :targeted="token.id === targetId"
      :selectable="selectableIds.includes(token.id)"
      :hp-label="labels.hp"
      :condition-label="labels.condition"
      :select-label="labels.selectTarget(token.name)"
      @select="emit('selectToken', $event)"
    />
  </div>
</template>

<style scoped>
.battlefield-roster { display: flex; flex-wrap: wrap; gap: 14px; justify-content: center; padding: 22px 12px; border: 1px solid rgb(90 110 125 / 55%); border-radius: 16px; background: linear-gradient(180deg, #131c26, #0b1118); }
</style>
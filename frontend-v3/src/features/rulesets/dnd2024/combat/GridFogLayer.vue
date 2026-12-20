<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { gridCellKey, type BattleToken } from './battleView'
import { computeVisibleCells } from './fogOfWar'
import type { RulesetGridBoard } from './types'

const props = withDefaults(defineProps<{
  board: RulesetGridBoard & { visible_cells?: Array<string | [number, number]> }
  tokens: BattleToken[]
  cellSize: number
  enabled: boolean
  isGm?: boolean
}>(), {
  isGm: false,
})

const explored = ref<Set<string>>(new Set())

const visibleSet = computed(() => {
  if (!props.enabled) return new Set<string>()
  return computeVisibleCells(props.board, props.tokens)
})

watch(
  () => props.board.id,
  () => { explored.value = new Set() },
)

watch(
  visibleSet,
  (next) => {
    if (!props.enabled || !next.size) return
    const merged = new Set(explored.value)
    let changed = false
    for (const key of next) {
      if (!merged.has(key)) {
        merged.add(key)
        changed = true
      }
    }
    if (changed) explored.value = merged
  },
  { immediate: true },
)

interface FogCell {
  key: string
  x: number
  y: number
  state: 'explored' | 'unseen'
}

const shroudedCells = computed<FogCell[]>(() => {
  if (!props.enabled) return []
  const vis = visibleSet.value
  const exp = explored.value
  const out: FogCell[] = []
  for (let y = 0; y < props.board.height; y += 1) {
    for (let x = 0; x < props.board.width; x += 1) {
      const key = gridCellKey(x, y)
      if (vis.has(key)) continue
      out.push({ key, x, y, state: exp.has(key) ? 'explored' : 'unseen' })
    }
  }
  return out
})

const unseenOpacity = computed(() => (props.isGm ? 0.36 : 0.84))
const exploredOpacity = computed(() => (props.isGm ? 0.18 : 0.46))
</script>

<template>
  <g v-if="enabled && shroudedCells.length" class="grid-fog-layer" pointer-events="none" data-testid="grid-fog-layer">
    <rect
      v-for="cell in shroudedCells"
      :key="`fog-${cell.key}`"
      :x="cell.x * cellSize"
      :y="cell.y * cellSize"
      :width="cellSize + 0.5"
      :height="cellSize + 0.5"
      fill="#050810"
      :opacity="cell.state === 'explored' ? exploredOpacity : unseenOpacity"
    />
  </g>
</template>

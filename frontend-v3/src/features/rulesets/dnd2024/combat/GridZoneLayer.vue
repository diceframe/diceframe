<script setup lang="ts">
import { computed } from 'vue'
import type { RulesetGridZone } from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  zones?: RulesetGridZone[] | null
  cellSize: number
}>()

function zoneTone(zone: RulesetGridZone): string {
  if (zone.level === 'heavily') return 'grid-zone-heavy'
  if (zone.level === 'lightly') return 'grid-zone-light'
  if (zone.difficult_terrain) return 'grid-zone-difficult'
  return 'grid-zone-area'
}

const cellItems = computed(() => {
  const out: Array<{ key: string; x: number; y: number; zoneId: string; level: string; tone: string }> = []
  for (const zone of props.zones || []) {
    const tone = zoneTone(zone)
    for (const raw of zone.cells || []) {
      const [px, py] = String(raw).split(',')
      const x = Number(px)
      const y = Number(py)
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue
      out.push({ key: `${zone.id}:${raw}`, x, y, zoneId: zone.id, level: zone.level, tone })
    }
  }
  return out
})

const wallItems = computed(() => {
  const out: Array<{
    zoneId: string
    x0: number
    y0: number
    x1: number
    y1: number
    blocksMovement: boolean
    blocksSight: boolean
    blocksLight: boolean
  }> = []
  for (const zone of props.zones || []) {
    const wall = zone.wall
    if (!wall) continue
    out.push({
      zoneId: zone.id,
      x0: wall.x0 * props.cellSize,
      y0: wall.y0 * props.cellSize,
      x1: wall.x1 * props.cellSize,
      y1: wall.y1 * props.cellSize,
      blocksMovement: wall.blocks_movement,
      blocksSight: wall.blocks_sight,
      blocksLight: wall.blocks_light,
    })
  }
  return out
})
</script>

<template>
  <g
    v-if="cellItems.length || wallItems.length"
    class="grid-zone-layer"
    pointer-events="none"
    aria-hidden="true"
    data-testid="grid-zone-layer"
  >
    <rect
      v-for="cell in cellItems"
      :key="`zc-${cell.key}`"
      :class="cell.tone"
      :x="cell.x * cellSize + 1"
      :y="cell.y * cellSize + 1"
      :width="cellSize - 2"
      :height="cellSize - 2"
      rx="3"
      :data-zone-id="cell.zoneId"
      :data-zone-level="cell.level"
    />
    <template v-for="wall in wallItems" :key="`zw-${wall.zoneId}`">
      <line
        class="grid-zone-wall-casing"
        :x1="wall.x0"
        :y1="wall.y0"
        :x2="wall.x1"
        :y2="wall.y1"
        :data-zone-id="wall.zoneId"
      />
      <line
        class="grid-zone-wall"
        :x1="wall.x0"
        :y1="wall.y0"
        :x2="wall.x1"
        :y2="wall.y1"
        :data-zone-id="wall.zoneId"
        :data-blocks-movement="wall.blocksMovement"
        :data-blocks-sight="wall.blocksSight"
        :data-blocks-light="wall.blocksLight"
      />
    </template>
  </g>
</template>

<style scoped>
.grid-zone-heavy {
  fill: rgb(18 12 36 / 62%);
  stroke: rgb(96 72 150 / 55%);
  stroke-width: 1;
}
.grid-zone-light {
  fill: rgb(120 110 168 / 26%);
  stroke: rgb(150 140 200 / 38%);
  stroke-width: 1;
}
.grid-zone-difficult {
  fill: rgb(96 74 42 / 24%);
  stroke: rgb(158 124 70 / 55%);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
.grid-zone-area {
  fill: rgb(196 108 42 / 20%);
  stroke: rgb(236 160 86 / 50%);
  stroke-width: 1;
}
.grid-zone-wall-casing {
  stroke: #070b10;
  stroke-width: 5;
  stroke-linecap: round;
}
.grid-zone-wall {
  stroke: #ffb86b;
  stroke-width: 2.4;
  stroke-linecap: round;
}
</style>

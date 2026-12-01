<script setup lang="ts">
import { computed } from 'vue'
import type { TacticalSceneWallProjection } from '@/api/tacticalScene'

const props = defineProps<{ walls: Record<string, TacticalSceneWallProjection> }>()

const items = computed(() => Object.values(props.walls).map(wall => {
  const { x0, y0, x1, y1 } = wall.endpoints
  const mx = (x0 + x1) / 2
  const my = (y0 + y1) / 2
  const angle = (Math.atan2(y1 - y0, x1 - x0) * 180) / Math.PI
  const isDoor = wall.door > 0
  const isSecret = wall.door === 2
  const isOpen = isDoor && wall.door_state === 1
  const isLocked = isDoor && wall.door_state === 2
  return { wall, mx, my, angle, isDoor, isSecret, isOpen, isLocked }
}))
</script>

<template>
  <g data-testid="board-walls" class="board-walls" pointer-events="none">
    <!-- Soft shadow casing beneath walls for crisp separation over bright map art -->
    <line
      v-for="item in items"
      :key="`casing-${item.wall.canonical_id}`"
      :x1="item.wall.endpoints.x0"
      :y1="item.wall.endpoints.y0"
      :x2="item.wall.endpoints.x1"
      :y2="item.wall.endpoints.y1"
      :class="['board-wall-casing', { 'board-wall-open': item.isOpen }]"
      vector-effect="non-scaling-stroke"
    />

    <!-- Primary wall / door lines -->
    <line
      v-for="item in items"
      :key="item.wall.canonical_id"
      :x1="item.wall.endpoints.x0"
      :y1="item.wall.endpoints.y0"
      :x2="item.wall.endpoints.x1"
      :y2="item.wall.endpoints.y1"
      :class="[
        'board-wall',
        {
          'board-wall-door': item.isDoor,
          'board-wall-secret': item.isSecret,
          'board-wall-open': item.isOpen,
          'board-wall-locked': item.isLocked,
        },
      ]"
      vector-effect="non-scaling-stroke"
      data-testid="board-wall"
    />

    <!-- Door midpoint medallions (open / closed / locked / secret) -->
    <g
      v-for="item in items.filter(i => i.isDoor)"
      :key="`door-${item.wall.canonical_id}`"
      :transform="`translate(${item.mx},${item.my})`"
      class="board-door-badge"
      :class="{
        'is-open': item.isOpen,
        'is-locked': item.isLocked,
        'is-secret': item.isSecret,
      }"
    >
      <rect x="-11" y="-11" width="22" height="22" rx="6" class="board-door-badge-bg" vector-effect="non-scaling-stroke" />
      <!-- Locked icon -->
      <path
        v-if="item.isLocked"
        d="M-4 0h8v6h-8zM-2.5 0v-2.2a2.5 2.5 0 0 1 5 0V0"
        class="board-door-badge-icon"
        fill="none"
        vector-effect="non-scaling-stroke"
      />
      <!-- Secret door eye/diamond glyph -->
      <path
        v-else-if="item.isSecret"
        d="M0 -5L5 0L0 5L-5 0Z"
        class="board-door-badge-icon"
        fill="none"
        vector-effect="non-scaling-stroke"
      />
      <!-- Open door swing icon -->
      <path
        v-else-if="item.isOpen"
        d="M-5 4V-5H4M-5 -5L3 3"
        class="board-door-badge-icon"
        fill="none"
        vector-effect="non-scaling-stroke"
      />
      <!-- Closed door panel icon -->
      <path
        v-else
        d="M-4 -5h8v10h-8zM2 0h0.1"
        class="board-door-badge-icon"
        fill="none"
        vector-effect="non-scaling-stroke"
      />
    </g>
  </g>
</template>

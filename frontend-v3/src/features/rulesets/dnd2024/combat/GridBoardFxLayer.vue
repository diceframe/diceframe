<script setup lang="ts">
import { computed } from 'vue'
import type { CombatFxItem } from './combatFx'

export interface FxTokenCenter {
  id: string
  cx: number
  cy: number
  r: number
}

const props = defineProps<{
  items: CombatFxItem[]
  centers: FxTokenCenter[]
}>()

const SPARK_ANGLES = [0, 45, 90, 135, 180, 225, 270, 315] as const

const resolved = computed(() => {
  const byId = new Map(props.centers.map(c => [c.id, c]))
  return props.items
    .map(item => {
      const target = byId.get(item.targetId)
      if (!target) return null
      const source = item.sourceId ? byId.get(item.sourceId) : undefined
      const dx = source ? target.cx - source.cx : 0
      const dy = source ? target.cy - source.cy : 0
      const dist = Math.hypot(dx, dy)
      return { item, target, source, dist }
    })
    .filter((entry): entry is NonNullable<typeof entry> => Boolean(entry))
})
</script>

<template>
  <g v-if="resolved.length" class="grid-fx-layer" pointer-events="none" data-testid="grid-fx-layer">
    <template v-for="entry in resolved" :key="entry.item.key">
      <!-- Projectile / Slash Streak -->
      <g
        v-if="entry.item.kind === 'projectile' && entry.source && entry.dist > 4"
        class="fx-projectile"
        :style="{ animationDelay: `${entry.item.delay}s` }"
      >
        <line
          :x1="entry.source.cx"
          :y1="entry.source.cy"
          :x2="entry.target.cx"
          :y2="entry.target.cy"
          :stroke="entry.item.glow"
          stroke-width="6"
          stroke-linecap="round"
          class="fx-beam-glow"
        />
        <line
          :x1="entry.source.cx"
          :y1="entry.source.cy"
          :x2="entry.target.cx"
          :y2="entry.target.cy"
          :stroke="entry.item.color"
          stroke-width="2.4"
          stroke-linecap="round"
          class="fx-beam-core"
        />
      </g>

      <!-- Impact Burst / Critical Starburst -->
      <g
        v-else-if="entry.item.kind === 'burst' || entry.item.kind === 'crit'"
        :transform="`translate(${entry.target.cx}, ${entry.target.cy})`"
      >
        <circle
          class="fx-ring"
          :class="{ 'is-crit': entry.item.kind === 'crit' }"
          :r="entry.target.r * (entry.item.kind === 'crit' ? 1.55 : 1.25)"
          :stroke="entry.item.color"
          :fill="entry.item.glow"
          :style="{ animationDelay: `${entry.item.delay}s` }"
        />
        <g
          class="fx-sparks"
          :style="{ animationDelay: `${entry.item.delay}s` }"
        >
          <line
            v-for="deg in SPARK_ANGLES"
            :key="deg"
            :x1="Math.cos((deg * Math.PI) / 180) * (entry.target.r * 0.45)"
            :y1="Math.sin((deg * Math.PI) / 180) * (entry.target.r * 0.45)"
            :x2="Math.cos((deg * Math.PI) / 180) * (entry.target.r * (entry.item.kind === 'crit' ? 1.85 : 1.35))"
            :y2="Math.sin((deg * Math.PI) / 180) * (entry.target.r * (entry.item.kind === 'crit' ? 1.85 : 1.35))"
            :stroke="entry.item.color"
            :stroke-width="entry.item.kind === 'crit' ? 2.4 : 1.7"
            stroke-linecap="round"
          />
        </g>
      </g>

      <!-- Heal Bloom -->
      <g
        v-else-if="entry.item.kind === 'heal'"
        :transform="`translate(${entry.target.cx}, ${entry.target.cy})`"
      >
        <circle
          class="fx-heal-ring"
          :r="entry.target.r * 1.25"
          :stroke="entry.item.color"
          :fill="entry.item.glow"
          :style="{ animationDelay: `${entry.item.delay}s` }"
        />
        <path
          d="M-5 0 H5 M0 -5 V5"
          class="fx-heal-plus"
          :stroke="entry.item.color"
          stroke-width="2.2"
          stroke-linecap="round"
          :style="{ animationDelay: `${entry.item.delay}s` }"
        />
      </g>

      <!-- Deflected / Miss Glint -->
      <g
        v-else-if="entry.item.kind === 'miss'"
        :transform="`translate(${entry.target.cx}, ${entry.target.cy})`"
      >
        <circle
          class="fx-miss-ring"
          :r="entry.target.r * 1.05"
          :stroke="entry.item.color"
          fill="none"
          :style="{ animationDelay: `${entry.item.delay}s` }"
        />
      </g>
    </template>
  </g>
</template>

<style scoped>
.fx-projectile { opacity: 0; animation: fxBeamFlash 0.38s ease-out both; }
.fx-beam-core { stroke-dasharray: 260; stroke-dashoffset: 260; animation: fxBeamTravel 0.32s cubic-bezier(0.2, 0.8, 0.2, 1) both; }
.fx-ring {
  fill-opacity: 0.32;
  stroke-width: 2.2;
  transform-box: fill-box;
  transform-origin: center;
  opacity: 0;
  animation: fxBurstRing 0.56s cubic-bezier(0.16, 1, 0.3, 1) both;
}
.fx-ring.is-crit { stroke-width: 3.2; animation-duration: 0.7s; }
.fx-sparks {
  transform-box: fill-box;
  transform-origin: center;
  opacity: 0;
  animation: fxSparksOut 0.52s cubic-bezier(0.16, 1, 0.3, 1) both;
}
.fx-heal-ring {
  fill-opacity: 0.28;
  stroke-width: 2;
  transform-box: fill-box;
  transform-origin: center;
  opacity: 0;
  animation: fxHealBloom 0.76s ease-out both;
}
.fx-heal-plus {
  opacity: 0;
  animation: fxHealRise 0.76s ease-out both;
}
.fx-miss-ring {
  stroke-width: 1.6;
  stroke-dasharray: 4 3;
  transform-box: fill-box;
  transform-origin: center;
  opacity: 0;
  animation: fxBurstRing 0.44s ease-out both;
}
@keyframes fxBeamFlash {
  0% { opacity: 0; }
  22% { opacity: 1; }
  100% { opacity: 0; }
}
@keyframes fxBeamTravel {
  0% { stroke-dashoffset: 260; }
  100% { stroke-dashoffset: 0; }
}
@keyframes fxBurstRing {
  0% { opacity: 0.95; transform: scale(0.32); }
  55% { opacity: 0.85; transform: scale(1.08); }
  100% { opacity: 0; transform: scale(1.36); }
}
@keyframes fxSparksOut {
  0% { opacity: 0.95; transform: scale(0.35); }
  65% { opacity: 0.8; transform: scale(1.05); }
  100% { opacity: 0; transform: scale(1.3); }
}
@keyframes fxHealBloom {
  0% { opacity: 0; transform: scale(0.5); }
  35% { opacity: 0.9; transform: scale(1.02); }
  100% { opacity: 0; transform: scale(1.25); }
}
@keyframes fxHealRise {
  0% { opacity: 0; transform: translateY(4px) scale(0.8); }
  35% { opacity: 1; transform: translateY(-4px) scale(1.1); }
  100% { opacity: 0; transform: translateY(-16px) scale(1); }
}
@media (prefers-reduced-motion: reduce) {
  .fx-projectile, .fx-beam-core, .fx-ring, .fx-sparks, .fx-heal-ring, .fx-heal-plus, .fx-miss-ring {
    animation: none;
    opacity: 0;
  }
}
</style>

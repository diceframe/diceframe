<script setup lang="ts">
import { computed, useId } from 'vue'
import type { TacticalSceneEnvironment, TacticalSceneLightProjection } from '@/api/tacticalScene'
import { lightConePath } from './boardVisuals'

const props = defineProps<{
  // Seat projections drop hidden lights server-side and carry no `hidden`
  // field; GM documents still include it, so accept it optionally and filter.
  lights: Record<string, TacticalSceneLightProjection & { hidden?: boolean }>
  environment?: TacticalSceneEnvironment | null
  rect?: { x: number; y: number; width: number; height: number } | null
}>()

const uid = useId()
const dimMaskId = computed(() => `board-light-dim-${uid}`)
const brightMaskId = computed(() => `board-light-bright-${uid}`)
const dimGradId = computed(() => `board-light-dim-g-${uid}`)
const brightGradId = computed(() => `board-light-bright-g-${uid}`)
const darknessMaskId = computed(() => `board-darkness-mask-${uid}`)
const darknessCutGradId = computed(() => `board-darkness-cut-${uid}`)

function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value))
}

const items = computed(() => Object.values(props.lights)
  .filter(light => light.hidden !== true && (light.radius.dim > 0 || light.radius.bright > 0))
  .map((light, index) => {
    const maxRadius = Math.max(light.radius.dim, light.radius.bright, 1)
    const isCone = light.angle > 0 && light.angle < 360
    const coneClipId = `board-light-cone-${uid}-${index}`
    return {
      light,
      color: light.color || '#ffd27f',
      dimOpacity: 0.14 * clamp01(light.intensity),
      brightOpacity: 0.3 * clamp01(light.intensity),
      maxRadius,
      isCone,
      coneClipId,
      conePath: isCone
        ? lightConePath(light.position.x, light.position.y, maxRadius * 1.05, light.rotation, light.angle)
        : '',
    }
  }))

const darknessOpacity = computed(() => {
  const env = props.environment
  if (!env || env.global_illumination) return 0
  return clamp01(env.darkness) * 0.72
})
</script>

<template>
  <g data-testid="board-lights" class="board-lights" pointer-events="none">
    <defs>
      <!-- Radial falloff masks turn solid fill circles into feathered tabletop glows -->
      <radialGradient :id="dimGradId" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#ffffff" stop-opacity="1" />
        <stop offset="48%" stop-color="#ffffff" stop-opacity="0.65" />
        <stop offset="82%" stop-color="#ffffff" stop-opacity="0.2" />
        <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
      </radialGradient>
      <radialGradient :id="brightGradId" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#ffffff" stop-opacity="1" />
        <stop offset="55%" stop-color="#ffffff" stop-opacity="0.82" />
        <stop offset="85%" stop-color="#ffffff" stop-opacity="0.24" />
        <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
      </radialGradient>
      <mask :id="dimMaskId" maskContentUnits="objectBoundingBox">
        <rect x="0" y="0" width="1" height="1" :fill="`url(#${dimGradId})`" />
      </mask>
      <mask :id="brightMaskId" maskContentUnits="objectBoundingBox">
        <rect x="0" y="0" width="1" height="1" :fill="`url(#${brightGradId})`" />
      </mask>

      <!-- Darkness mask: white keeps darkness, black punches warm light pools through -->
      <radialGradient :id="darknessCutGradId" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#000000" stop-opacity="0.96" />
        <stop offset="52%" stop-color="#000000" stop-opacity="0.72" />
        <stop offset="100%" stop-color="#000000" stop-opacity="0" />
      </radialGradient>
      <mask v-if="darknessOpacity > 0 && rect" :id="darknessMaskId">
        <rect :x="rect.x" :y="rect.y" :width="rect.width" :height="rect.height" fill="#ffffff" />
        <g v-for="item in items" :key="`cut-${item.light.canonical_id}`" :clip-path="item.isCone ? `url(#${item.coneClipId})` : undefined">
          <ellipse
            :cx="item.light.position.x"
            :cy="item.light.position.y"
            :rx="item.maxRadius"
            :ry="item.maxRadius"
            :fill="`url(#${darknessCutGradId})`"
          />
        </g>
      </mask>

      <clipPath v-for="item in items.filter(i => i.isCone)" :key="`clip-${item.light.canonical_id}`" :id="item.coneClipId">
        <path :d="item.conePath" />
      </clipPath>
    </defs>

    <!-- Ambient darkness shroud (respects environment.darkness + global_illumination) -->
    <rect
      v-if="darknessOpacity > 0 && rect && rect.width > 0 && rect.height > 0"
      :x="rect.x"
      :y="rect.y"
      :width="rect.width"
      :height="rect.height"
      class="board-darkness-overlay"
      :opacity="darknessOpacity"
      :mask="`url(#${darknessMaskId})`"
    />

    <!-- Feathered additive light pools -->
    <g class="board-lights-glow-layer">
      <g
        v-for="item in items"
        :key="item.light.canonical_id"
        data-testid="board-light"
        :clip-path="item.isCone ? `url(#${item.coneClipId})` : undefined"
      >
        <circle
          v-if="item.light.radius.dim > 0"
          :cx="item.light.position.x"
          :cy="item.light.position.y"
          :r="item.light.radius.dim"
          :fill="item.color"
          :opacity="item.dimOpacity"
          :mask="`url(#${dimMaskId})`"
        />
        <circle
          v-if="item.light.radius.bright > 0"
          :cx="item.light.position.x"
          :cy="item.light.position.y"
          :r="item.light.radius.bright"
          :fill="item.color"
          :opacity="item.brightOpacity"
          :mask="`url(#${brightMaskId})`"
        />
      </g>
    </g>

    <!-- Subtle warm source sparks (outside [data-testid="board-light"] circles) -->
    <g class="board-lights-cores">
      <ellipse
        v-for="item in items"
        :key="`core-${item.light.canonical_id}`"
        :cx="item.light.position.x"
        :cy="item.light.position.y"
        :rx="Math.max(3, Math.min(8, item.maxRadius * 0.045))"
        :ry="Math.max(3, Math.min(8, item.maxRadius * 0.045))"
        :fill="item.color"
        :opacity="Math.min(0.85, 0.35 + item.light.intensity * 0.45)"
      />
    </g>
  </g>
</template>

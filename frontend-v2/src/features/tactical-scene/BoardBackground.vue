<script setup lang="ts">
import { computed, useId } from 'vue'
import type { TacticalSceneAssetRef } from '@/api/tacticalScene'
import { useLocale } from '@/composables/useLocale'
import { tacticalSceneCopy } from './copy'
import { useSceneAssetUrl } from './useSceneAssetUrl'

const props = defineProps<{
  background: TacticalSceneAssetRef | null
  rect: { x: number; y: number; width: number; height: number }
  coreRect?: { x: number; y: number; width: number; height: number } | null
  gameKey?: string
}>()

const uid = useId()
const { locale } = useLocale()
const copy = computed(() => tacticalSceneCopy(locale.value))
const sourcePath = computed(() => props.background?.source_path || '')
// DiceFrame-managed uploads / generated images resolve via authenticated blob
// endpoints; external/static paths render as-is and degrade to a placeholder.
const { resolvedUrl, failed, markFailed } = useSceneAssetUrl(sourcePath, () => props.gameKey)
const noteSize = computed(() => Math.max(12, Math.min(props.rect.width, props.rect.height) / 18))

const texturePatternId = computed(() => `board-bg-tex-${uid}`)
const vignetteGradId = computed(() => `board-bg-vig-${uid}`)
const emptyGradId = computed(() => `board-bg-empty-${uid}`)

const cornerSize = computed(() => Math.max(16, Math.min(props.rect.width, props.rect.height) * 0.035))
const showCoreOutline = computed(() => {
  const c = props.coreRect
  if (!c || !(c.width > 0) || !(c.height > 0)) return false
  return Math.abs(c.width - props.rect.width) > 1 || Math.abs(c.height - props.rect.height) > 1
})
</script>

<template>
  <g data-testid="board-background">
    <defs>
      <radialGradient :id="emptyGradId" cx="50%" cy="44%" r="68%">
        <stop offset="0%" stop-color="var(--df-surface-2)" />
        <stop offset="68%" stop-color="var(--df-surface-1)" />
        <stop offset="100%" stop-color="var(--df-canvas)" />
      </radialGradient>
      <radialGradient :id="vignetteGradId" cx="50%" cy="50%" r="72%">
        <stop offset="58%" stop-color="#000000" stop-opacity="0" />
        <stop offset="100%" stop-color="#000000" stop-opacity="0.34" />
      </radialGradient>
      <pattern :id="texturePatternId" width="36" height="36" patternUnits="userSpaceOnUse">
        <path d="M 36 0 L 0 0 0 36" fill="none" stroke="var(--df-accent)" stroke-opacity="0.045" stroke-width="1" />
        <circle cx="18" cy="18" r="1" fill="var(--df-accent)" fill-opacity="0.09" />
      </pattern>
    </defs>

    <!-- Board slab shadow: a cheap offset translucent rect instead of an SVG
         filter over the whole (potentially huge) map image. -->
    <rect
      v-if="rect.width > 0 && rect.height > 0"
      :x="rect.x + 6"
      :y="rect.y + 10"
      :width="rect.width"
      :height="rect.height"
      class="board-background-shadow"
      pointer-events="none"
    />
    <rect
      v-if="rect.width > 0 && rect.height > 0"
      :x="rect.x"
      :y="rect.y"
      :width="rect.width"
      :height="rect.height"
      class="board-background-slab"
    />

    <image
      v-if="resolvedUrl && !failed"
      :href="resolvedUrl"
      :x="rect.x"
      :y="rect.y"
      :width="rect.width"
      :height="rect.height"
      preserveAspectRatio="none"
      data-testid="board-background-image"
      @error="markFailed"
    />
    <g v-else>
      <rect
        :x="rect.x"
        :y="rect.y"
        :width="rect.width"
        :height="rect.height"
        class="board-background-empty"
        :fill="`url(#${emptyGradId})`"
      />
      <rect
        v-if="rect.width > 0 && rect.height > 0"
        :x="rect.x"
        :y="rect.y"
        :width="rect.width"
        :height="rect.height"
        :fill="`url(#${texturePatternId})`"
        class="board-background-texture"
      />
      <text
        v-if="sourcePath && failed"
        :x="rect.x + rect.width / 2"
        :y="rect.y + rect.height / 2"
        :font-size="noteSize"
        text-anchor="middle"
        dominant-baseline="middle"
        class="board-background-note"
        data-testid="board-background-fallback"
      >{{ copy.backgroundUnavailable }}</text>
    </g>

    <!-- Subtle tabletop vignette + double decorative frame -->
    <g v-if="rect.width > 0 && rect.height > 0" class="board-background-frame-group" pointer-events="none">
      <rect
        :x="rect.x"
        :y="rect.y"
        :width="rect.width"
        :height="rect.height"
        :fill="`url(#${vignetteGradId})`"
      />
      <rect
        :x="rect.x"
        :y="rect.y"
        :width="rect.width"
        :height="rect.height"
        class="board-background-border"
        vector-effect="non-scaling-stroke"
      />
      <rect
        v-if="showCoreOutline && coreRect"
        :x="coreRect.x"
        :y="coreRect.y"
        :width="coreRect.width"
        :height="coreRect.height"
        class="board-core-bounds"
        vector-effect="non-scaling-stroke"
      />
      <!-- Corner cartographic brackets -->
      <path
        class="board-corner-accent"
        vector-effect="non-scaling-stroke"
        :d="`M${rect.x} ${rect.y + cornerSize}V${rect.y}H${rect.x + cornerSize}`
          + ` M${rect.x + rect.width - cornerSize} ${rect.y}H${rect.x + rect.width}V${rect.y + cornerSize}`
          + ` M${rect.x} ${rect.y + rect.height - cornerSize}V${rect.y + rect.height}H${rect.x + cornerSize}`
          + ` M${rect.x + rect.width - cornerSize} ${rect.y + rect.height}H${rect.x + rect.width}V${rect.y + rect.height - cornerSize}`"
      />
    </g>
  </g>
</template>

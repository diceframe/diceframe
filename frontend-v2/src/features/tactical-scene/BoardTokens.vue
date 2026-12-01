<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import type { TacticalSceneTokenProjection } from '@/api/tacticalScene'
import { useLocale } from '@/composables/useLocale'
import { tacticalSceneCopy } from './copy'
import { projectTokenBars, tokenDisplayName } from './tokenDisplay'
import { dispositionPalette, hpBarColor, tokenInitials } from './boardVisuals'

const props = withDefaults(defineProps<{
  tokens: Record<string, TacticalSceneTokenProjection>
  cellSize: number
  selectedId?: string | null
  showLabels?: boolean
}>(), {
  showLabels: true,
})

const emit = defineEmits<{
  select: [id: string]
}>()

const uid = useId()
const { locale } = useLocale()
const copy = computed(() => tacticalSceneCopy(locale.value))

const items = computed(() => Object.values(props.tokens).map((token, index) => {
  const width = Math.max(0, token.size.width) * props.cellSize
  const height = Math.max(0, token.size.height) * props.cellSize
  const cx = width / 2
  const cy = height / 2
  const radius = Math.min(width, height) * 0.43
  const label = tokenDisplayName(token)
  const palette = dispositionPalette(token.disposition)
  const bars = projectTokenBars(token.bars).filter(b => b.hasValues && b.max && b.max > 0)
  const primaryBar = bars[0] ?? null
  const barRatio = primaryBar && primaryBar.value !== null && primaryBar.max
    ? Math.max(0, Math.min(1, primaryBar.value / primaryBar.max))
    : null
  return {
    token,
    width,
    height,
    cx,
    cy,
    radius,
    url: token.texture?.source_path || '',
    palette,
    label,
    shortLabel: label.length > 16 ? `${label.slice(0, 15)}…` : label,
    initials: tokenInitials(label),
    clipId: `board-tok-clip-${uid}-${index}`,
    barRatio,
    barColor: barRatio !== null ? hpBarColor(barRatio) : '',
  }
}))

const glossGradId = computed(() => `board-tok-gloss-${uid}`)
const shadowFilterId = computed(() => `board-tok-shadow-${uid}`)

// Failed loads are keyed by id + URL so a changed texture retries naturally.
const failed = ref(new Set<string>())
function failedKey(id: string, url: string): string { return `${id}|${url}` }
function onImageError(id: string, url: string) { failed.value.add(failedKey(id, url)) }

function onKeydown(id: string, event: KeyboardEvent) {
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    emit('select', id)
  }
}
</script>

<template>
  <g data-testid="board-tokens">
    <defs>
      <radialGradient :id="glossGradId" cx="32%" cy="26%" r="70%">
        <stop offset="0%" stop-color="#ffffff" stop-opacity="0.34" />
        <stop offset="52%" stop-color="#ffffff" stop-opacity="0.04" />
        <stop offset="100%" stop-color="#000000" stop-opacity="0.38" />
      </radialGradient>
      <filter :id="shadowFilterId" x="-25%" y="-25%" width="150%" height="150%">
        <feDropShadow dx="0" dy="3" stdDeviation="3.5" flood-color="#000000" flood-opacity="0.58" />
      </filter>
      <!-- Use ellipse in clipPath so [data-testid="board-tokens"] circle counts stay exact for texture fallbacks -->
      <clipPath v-for="item in items" :key="`clip-${item.token.canonical_id}`" :id="item.clipId">
        <ellipse :cx="item.cx" :cy="item.cy" :rx="item.radius" :ry="item.radius" />
      </clipPath>
    </defs>

    <g
      v-for="item in items"
      :key="item.token.canonical_id"
      :transform="`translate(${item.token.position.x},${item.token.position.y})`"
      :opacity="item.token.alpha"
      class="board-token"
      :class="{ selected: selectedId === item.token.canonical_id }"
      role="button"
      tabindex="0"
      :aria-label="`${copy.boardLabel}: ${item.label}`"
      :aria-pressed="selectedId === item.token.canonical_id"
      data-testid="board-token"
      :data-id="item.token.canonical_id"
      @pointerdown.stop
      @click="emit('select', item.token.canonical_id)"
      @keydown="onKeydown(item.token.canonical_id, $event)"
    >
      <!-- Ambient selection aura -->
      <ellipse
        v-if="selectedId === item.token.canonical_id"
        class="board-token-selected-aura"
        :cx="item.cx"
        :cy="item.cy"
        :rx="item.radius + 7"
        :ry="item.radius + 7"
        fill="none"
        vector-effect="non-scaling-stroke"
      />

      <!-- Grounded contact shadow -->
      <ellipse
        class="board-token-shadow"
        :cx="item.cx"
        :cy="item.cy + item.radius * 0.12"
        :rx="item.radius * 0.96"
        :ry="item.radius * 0.88"
      />

      <!-- Rotating token medallion -->
      <g :transform="`rotate(${item.token.rotation} ${item.cx} ${item.cy})`">
        <!-- Facing pointer arrow (Foundry 0° = south/+Y) -->
        <path
          v-if="item.radius > 6"
          class="board-token-facing"
          :fill="item.palette.rim"
          :d="`M${item.cx} ${(item.cy + item.radius + Math.max(4, item.radius * 0.22)).toFixed(1)}`
            + `L${(item.cx - Math.max(4, item.radius * 0.16)).toFixed(1)} ${(item.cy + item.radius - 1).toFixed(1)}`
            + `L${(item.cx + Math.max(4, item.radius * 0.16)).toFixed(1)} ${(item.cy + item.radius - 1).toFixed(1)}Z`"
        />

        <!-- Artwork or spherical disposition emblem -->
        <g v-if="item.url && !failed.has(failedKey(item.token.canonical_id, item.url))" :filter="`url(#${shadowFilterId})`">
          <image
            :href="item.url"
            :x="item.cx - item.radius"
            :y="item.cy - item.radius"
            :width="item.radius * 2"
            :height="item.radius * 2"
            :clip-path="`url(#${item.clipId})`"
            preserveAspectRatio="xMidYMid slice"
            @error="onImageError(item.token.canonical_id, item.url)"
          />
          <ellipse
            :cx="item.cx"
            :cy="item.cy"
            :rx="item.radius"
            :ry="item.radius"
            :fill="`url(#${glossGradId})`"
            pointer-events="none"
          />
        </g>
        <g v-else :filter="`url(#${shadowFilterId})`">
          <circle
            :cx="item.cx"
            :cy="item.cy"
            :r="item.radius"
            :fill="item.palette.core"
            class="board-token-fallback"
            vector-effect="non-scaling-stroke"
          />
          <ellipse
            :cx="item.cx"
            :cy="item.cy"
            :rx="item.radius"
            :ry="item.radius"
            :fill="`url(#${glossGradId})`"
            pointer-events="none"
          />
        </g>

        <!-- Double metallic disposition bezel -->
        <ellipse
          :cx="item.cx"
          :cy="item.cy"
          :rx="item.radius"
          :ry="item.radius"
          fill="none"
          :stroke="item.palette.rim"
          class="board-token-ring-outer"
          vector-effect="non-scaling-stroke"
        />
        <ellipse
          :cx="item.cx"
          :cy="item.cy"
          :rx="Math.max(1, item.radius - Math.max(2, item.radius * 0.08))"
          :ry="Math.max(1, item.radius - Math.max(2, item.radius * 0.08))"
          fill="none"
          class="board-token-ring-inner"
          vector-effect="non-scaling-stroke"
        />
      </g>

      <!-- Upright initials when no texture is loaded -->
      <text
        v-if="!item.url || failed.has(failedKey(item.token.canonical_id, item.url))"
        :x="item.cx"
        :y="item.cy"
        :font-size="Math.max(11, item.radius * 0.72)"
        text-anchor="middle"
        dominant-baseline="central"
        class="board-token-initials"
        pointer-events="none"
      >{{ item.initials }}</text>

      <!-- Compact on-board resource bar (when bar values exist in projection) -->
      <g v-if="item.barRatio !== null" class="board-token-bar" pointer-events="none">
        <rect
          :x="item.cx - item.radius * 0.9"
          :y="item.cy + item.radius + 3"
          :width="item.radius * 1.8"
          :height="Math.max(5, item.radius * 0.16)"
          rx="3"
          class="board-token-bar-track"
        />
        <rect
          :x="item.cx - item.radius * 0.9 + 1"
          :y="item.cy + item.radius + 4"
          :width="Math.max(0, (item.radius * 1.8 - 2) * item.barRatio)"
          :height="Math.max(3, item.radius * 0.16 - 2)"
          rx="2"
          :fill="item.barColor"
        />
      </g>

      <!-- Crisp tabletop nameplate pill -->
      <g
        v-if="showLabels && item.label"
        class="board-token-nameplate"
        pointer-events="none"
        :transform="`translate(${item.cx}, ${item.cy + item.radius + (item.barRatio !== null ? Math.max(18, item.radius * 0.42) : Math.max(13, item.radius * 0.34))})`"
      >
        <rect
          :x="-Math.max(item.radius * 0.95, item.shortLabel.length * Math.max(5, item.radius * 0.16) + 12) / 2"
          :y="-Math.max(8, item.radius * 0.22)"
          :width="Math.max(item.radius * 0.95, item.shortLabel.length * Math.max(5, item.radius * 0.16) + 12)"
          :height="Math.max(16, item.radius * 0.44)"
          rx="5"
          class="board-token-nameplate-bg"
        />
        <text
          text-anchor="middle"
          dominant-baseline="central"
          :font-size="Math.max(10, Math.min(18, item.radius * 0.29))"
          class="board-token-nameplate-text"
        >{{ item.shortLabel }}</text>
      </g>

      <rect
        v-if="selectedId === item.token.canonical_id"
        class="board-token-selected-ring"
        :x="item.cx - item.radius - 3"
        :y="item.cy - item.radius - 3"
        :width="(item.radius + 3) * 2"
        :height="(item.radius + 3) * 2"
        :rx="item.radius + 3"
        fill="none"
        vector-effect="non-scaling-stroke"
      />
      <!-- Transparent hit area keeps the whole cell clickable / tappable. -->
      <rect class="board-token-hit" :width="item.width" :height="item.height" fill="transparent" />
    </g>
  </g>
</template>

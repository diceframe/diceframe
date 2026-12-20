<script setup lang="ts">
import { ref } from 'vue'
import { resolveBuiltinPortrait } from '@/utils/portraits'
import { hpBarColor, type BattleToken } from './battleView'
import type { Floater } from './feedback'

export interface TokenRenderItem {
  token: BattleToken
  box: { x: number; y: number; w: number; h: number; cx: number; cy: number; r: number }
  hue: number
  initials: string
  shortName: string
  portraitUrl?: string
  /** Floating combat results for this unit (damage, conditions, …). */
  floaters?: Floater[]
}

export interface GhostRenderItem {
  cx: number
  cy: number
  r: number
  hue: number
  initials: string
  valid: boolean
}

const props = defineProps<{
  tokenItems: TokenRenderItem[]
  ghost: GhostRenderItem | null
  targetId: string
  selectableIds: string[]
  previewIds: Set<string>
  ruleId?: string
  uid?: string
}>()

const emit = defineEmits<{
  tokenPointerDown: [event: PointerEvent, token: BattleToken]
  hoverToken: [tokenId: string]
  selectToken: [tokenId: string]
}>()

const failedImages = ref<Record<string, boolean>>({})

function portraitHref(item: TokenRenderItem): string {
  if (failedImages.value[item.token.id]) return ''
  if (item.portraitUrl) return item.portraitUrl
  if (item.token.side !== 'enemy') {
    return resolveBuiltinPortrait(null, props.ruleId, item.token.id || item.token.name).image
  }
  return ''
}

function clipId(tokenId: string): string {
  const safe = tokenId.replace(/[^a-zA-Z0-9_-]/g, '_')
  return `gt-clip-${props.uid || 'b'}-${safe}`
}

function onImgError(tokenId: string): void {
  failedImages.value = { ...failedImages.value, [tokenId]: true }
}
</script>

<template>
  <defs>
    <clipPath v-for="item in tokenItems" :key="`clip-${item.token.id}`" :id="clipId(item.token.id)">
      <circle :cx="item.box.cx" :cy="item.box.cy" :r="Math.max(4, item.box.r - 1.2)" />
    </clipPath>
  </defs>

  <g v-if="ghost" class="grid-ghost" :class="{ invalid: !ghost.valid }" :style="{ '--ghost-hue': ghost.hue }">
    <circle :cx="ghost.cx" :cy="ghost.cy" :r="ghost.r" />
    <text :x="ghost.cx" :y="ghost.cy" text-anchor="middle" dominant-baseline="central">{{ ghost.initials }}</text>
  </g>

  <g
    v-for="item in tokenItems"
    :key="item.token.id"
    class="grid-token"
    :class="{ current: item.token.isCurrent, targeted: item.token.id === targetId, defeated: item.token.isDefeated, enemy: item.token.side === 'enemy' }"
    :style="{ '--token-hue': item.hue }"
    :data-token="item.token.id"
    role="button"
    :tabindex="selectableIds.includes(item.token.id) ? 0 : -1"
    @pointerdown="emit('tokenPointerDown', $event, item.token)"
    @pointerenter="emit('hoverToken', item.token.id)"
    @pointerleave="emit('hoverToken', '')"
    @keydown.enter="emit('selectToken', item.token.id)"
  >
    <!-- Soft ground drop shadow -->
    <ellipse
      :cx="item.box.cx"
      :cy="item.box.cy + item.box.r * 0.86"
      :rx="item.box.r * 0.88"
      :ry="item.box.r * 0.34"
      fill="rgba(0, 0, 0, 0.56)"
      pointer-events="none"
    />

    <circle v-if="item.token.zoneIds.length" class="grid-token-zone-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 7" />
    <circle v-if="previewIds.has(item.token.id)" class="grid-token-preview-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 10" />
    <circle v-if="item.token.isCurrent" class="grid-token-current-glow" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 5.5" />
    <circle v-if="item.token.isCurrent" class="grid-token-current-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 3.6" />
    <circle v-if="item.token.id === targetId" class="grid-token-target-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 3.6" />

    <!-- Token disc + initials fallback + circular portrait image -->
    <circle class="grid-token-body" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r" />
    <text class="grid-token-initial" :x="item.box.cx" :y="item.box.cy" text-anchor="middle" dominant-baseline="central">{{ item.initials }}</text>
    <image
      v-if="portraitHref(item)"
      :href="portraitHref(item)"
      :x="item.box.cx - item.box.r"
      :y="item.box.cy - item.box.r"
      :width="item.box.r * 2"
      :height="item.box.r * 2"
      preserveAspectRatio="xMidYMin slice"
      :clip-path="`url(#${clipId(item.token.id)})`"
      pointer-events="none"
      @error="onImgError(item.token.id)"
    />
    <!-- Metallic token rim over portrait -->
    <circle class="grid-token-rim" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r" pointer-events="none" />

    <!-- Condition count badge -->
    <g v-if="item.token.conditions.length && !item.token.isDefeated" pointer-events="none">
      <circle :cx="item.box.cx + item.box.r * 0.72" :cy="item.box.cy - item.box.r * 0.72" r="5.5" fill="#d9534f" stroke="#111827" stroke-width="1" />
      <text :x="item.box.cx + item.box.r * 0.72" :y="item.box.cy - item.box.r * 0.72" text-anchor="middle" dominant-baseline="central" font-size="7.5" fill="#fff" font-weight="700">{{ item.token.conditions.length }}</text>
    </g>

    <!-- HP Bar -->
    <rect :x="item.box.cx - item.box.r" :y="item.box.cy + item.box.r + 2" :width="item.box.r * 2" height="4.2" rx="2.1" fill="rgba(5,9,16,0.84)" stroke="rgba(255,255,255,0.16)" stroke-width="0.5" />
    <rect :x="item.box.cx - item.box.r + 0.6" :y="item.box.cy + item.box.r + 2.6" :width="Math.max(0, (item.box.r * 2 - 1.2) * item.token.hpRatio)" height="3" rx="1.5" :style="{ fill: hpBarColor(item.token.hpRatio) }" />

    <!-- Nameplate -->
    <g pointer-events="none" :transform="`translate(${item.box.cx}, ${item.box.cy + item.box.r + 12.2})`">
      <rect :x="-Math.max(18, item.shortName.length * 3.6 + 6)" y="-5.2" :width="Math.max(36, item.shortName.length * 7.2 + 12)" height="10.4" rx="4" fill="rgba(6,10,18,0.88)" stroke="rgba(255,255,255,0.14)" stroke-width="0.6" />
      <text text-anchor="middle" dominant-baseline="central" font-size="7.5" font-weight="600" fill="#f3f6fb">{{ item.shortName }}</text>
    </g>

    <!-- Animated combat floaters -->
    <text
      v-for="floater in item.floaters || []"
      :key="floater.key"
      class="grid-floater"
      :class="`kind-${floater.kind}`"
      :x="item.box.cx"
      :y="item.box.cy - item.box.r - 5 - floater.slot * 12"
      pointer-events="none"
    >{{ floater.text }}</text>
  </g>
</template>

<style scoped>
.grid-token { cursor: pointer; }
.grid-token.defeated { opacity: 0.4; filter: grayscale(0.8); }
.grid-token-body { fill: hsl(var(--token-hue) 46% 30%); }
.grid-token-rim { fill: none; stroke: hsl(var(--token-hue) 74% 72%); stroke-width: 1.9; }
.grid-token.current .grid-token-rim { stroke: #f8d27a; stroke-width: 2.3; }
.grid-token.enemy .grid-token-rim { stroke: #f87171; }
.grid-token-initial { fill: #ffffff; font-size: 10.5px; font-weight: 700; pointer-events: none; }
.grid-token-current-glow { fill: none; stroke: rgba(245, 206, 118, 0.34); stroke-width: 4; }
.grid-token-current-ring { fill: none; stroke: #f5d896; stroke-width: 2.2; }
.grid-token-target-ring { fill: none; stroke: #ff6b6b; stroke-width: 2.3; stroke-dasharray: 4 2.5; }
.grid-token-zone-ring { fill: none; stroke: #63c5da; stroke-width: 1.8; }
.grid-token-preview-ring { fill: none; stroke: #f0b45e; stroke-width: 2; stroke-dasharray: 4 3; }
.grid-ghost { opacity: 0.72; pointer-events: none; }
.grid-ghost circle { fill: hsl(var(--ghost-hue) 50% 42%); stroke: #f5d896; stroke-width: 1.5; stroke-dasharray: 4 3; }
.grid-ghost.invalid circle { stroke: #ef5350; }
.grid-ghost text { fill: #fff; font-size: 10px; font-weight: 700; }
.grid-floater {
  font-size: 11px;
  font-weight: 800;
  text-anchor: middle;
  fill: #ffd2cc;
  paint-order: stroke;
  stroke: rgba(8, 12, 18, 0.9);
  stroke-width: 2.5px;
  pointer-events: none;
  animation: gridFloaterRise 0.95s ease-out forwards;
}
.grid-floater.kind-heal { fill: #8ceea0; }
.grid-floater.kind-miss { fill: #a9bece; }
@keyframes gridFloaterRise {
  0% { opacity: 0; transform: translateY(4px); }
  18% { opacity: 1; transform: translateY(0); }
  100% { opacity: 0.95; transform: translateY(-6px); }
}
@media (prefers-reduced-motion: reduce) {
  .grid-floater { animation: none; }
}
</style>

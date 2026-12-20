<script setup lang="ts">
import { hpBarColor, type BattleToken } from './battleView'

export interface TokenRenderItem {
  token: BattleToken
  box: { x: number; y: number; w: number; h: number; cx: number; cy: number; r: number }
  hue: number
  initials: string
  shortName: string
}

export interface GhostRenderItem {
  cx: number
  cy: number
  r: number
  hue: number
  initials: string
  valid: boolean
}

defineProps<{
  tokenItems: TokenRenderItem[]
  ghost: GhostRenderItem | null
  targetId: string
  selectableIds: string[]
  previewIds: Set<string>
}>()

const emit = defineEmits<{
  tokenPointerDown: [event: PointerEvent, token: BattleToken]
  hoverToken: [tokenId: string]
  selectToken: [tokenId: string]
}>()
</script>

<template>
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
    <circle v-if="item.token.zoneIds.length" class="grid-token-zone-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 7" />
    <circle v-if="previewIds.has(item.token.id)" class="grid-token-preview-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 10" />
    <circle v-if="item.token.isCurrent" class="grid-token-current-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 4" />
    <circle v-if="item.token.id === targetId" class="grid-token-target-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 3.5" />
    <circle class="grid-token-body" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r" />
    <text class="grid-token-initial" :x="item.box.cx" :y="item.box.cy" text-anchor="middle" dominant-baseline="central">{{ item.initials }}</text>
    <g v-if="item.token.conditions.length && !item.token.isDefeated" pointer-events="none">
      <circle :cx="item.box.cx + item.box.r * 0.72" :cy="item.box.cy - item.box.r * 0.72" r="5.5" fill="#d9534f" />
      <text :x="item.box.cx + item.box.r * 0.72" :y="item.box.cy - item.box.r * 0.72" text-anchor="middle" dominant-baseline="central" font-size="7.5" fill="#fff" font-weight="700">{{ item.token.conditions.length }}</text>
    </g>
    <rect :x="item.box.cx - item.box.r" :y="item.box.cy + item.box.r + 1.5" :width="item.box.r * 2" height="4" rx="2" fill="rgba(0,0,0,0.65)" />
    <rect :x="item.box.cx - item.box.r + 0.5" :y="item.box.cy + item.box.r + 2" :width="Math.max(0, (item.box.r * 2 - 1) * item.token.hpRatio)" height="3" rx="1.5" :style="{ fill: hpBarColor(item.token.hpRatio) }" />
    <g pointer-events="none" :transform="`translate(${item.box.cx}, ${item.box.cy + item.box.r + 11.5})`">
      <rect :x="-Math.max(16, item.shortName.length * 3.4 + 6)" y="-5" :width="Math.max(32, item.shortName.length * 6.8 + 12)" height="10" rx="3.5" fill="rgba(8,14,22,0.82)" />
      <text text-anchor="middle" dominant-baseline="central" font-size="7.5" fill="#f2f6fa">{{ item.shortName }}</text>
    </g>
  </g>
</template>

<style scoped>
.grid-token { cursor: pointer; }
.grid-token.defeated { opacity: 0.42; }
.grid-token-body { fill: hsl(var(--token-hue) 48% 36%); stroke: hsl(var(--token-hue) 70% 72%); stroke-width: 1.6; }
.grid-token-initial { fill: #ffffff; font-size: 10.5px; font-weight: 700; pointer-events: none; }
.grid-token-current-ring { fill: none; stroke: #f5d896; stroke-width: 2.2; }
.grid-token-target-ring { fill: none; stroke: #ff7a6b; stroke-width: 2.2; }
.grid-token-zone-ring { fill: none; stroke: #63c5da; stroke-width: 1.8; }
.grid-token-preview-ring { fill: none; stroke: #f0b45e; stroke-width: 2; stroke-dasharray: 4 3; }
.grid-ghost { opacity: 0.72; pointer-events: none; }
.grid-ghost circle { fill: hsl(var(--ghost-hue) 50% 42%); stroke: #f5d896; stroke-width: 1.5; stroke-dasharray: 4 3; }
.grid-ghost.invalid circle { stroke: #ef5350; }
.grid-ghost text { fill: #fff; font-size: 10px; font-weight: 700; }
</style>

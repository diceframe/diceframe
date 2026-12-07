<script setup lang="ts">
import type { ExpressionType, TownNpc } from '../types'

defineProps<{
  npc: TownNpc
  expression?: ExpressionType
  imageUrl?: string
  size?: number
}>()
</script>

<template>
  <div
    class="town-portrait-frame"
    :style="{
      width: `${size ?? 138}px`,
      height: `${Math.round((size ?? 138) * 1.16)}px`,
      borderColor: npc.accentColor,
    }"
  >
    <img v-if="imageUrl" :src="imageUrl" :alt="npc.name" class="town-portrait-img" />
    <svg v-else viewBox="0 0 140 164" class="town-portrait-svg" aria-hidden="true">
      <defs>
        <linearGradient :id="`bg-${npc.id}`" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" :stop-color="npc.accentColor" stop-opacity="0.32" />
          <stop offset="100%" stop-color="#3a2315" stop-opacity="0.16" />
        </linearGradient>
      </defs>
      <rect width="140" height="164" :fill="`url(#bg-${npc.id})`" />
      <!-- Back hair -->
      <ellipse cx="70" cy="76" rx="46" ry="50" :fill="npc.hairColor" />
      <!-- Shoulders / Outfit -->
      <path d="M18 164 C20 120 44 108 70 108 C96 108 120 120 122 164 Z" :fill="npc.outfitColor" stroke="#2d1a10" stroke-width="3" />
      <!-- Collar / Scarf -->
      <path d="M44 114 Q70 132 96 114 L92 132 Q70 144 48 132 Z" :fill="npc.accentColor" stroke="#2d1a10" stroke-width="2" />
      <!-- Neck -->
      <rect x="60" y="94" width="20" height="22" rx="8" :fill="npc.skinColor" />
      <!-- Face -->
      <ellipse cx="70" cy="68" rx="34" ry="36" :fill="npc.skinColor" stroke="#2d1a10" stroke-width="2.5" />
      <!-- Front bangs -->
      <path
        d="M34 62 C36 28 104 28 106 62 C98 48 86 44 74 52 C68 42 54 44 44 54 Z"
        :fill="npc.hairColor"
        stroke="#2d1a10"
        stroke-width="2"
      />
      <!-- Cheeks -->
      <ellipse cx="49" cy="77" rx="6.5" ry="3.6" fill="#f28482" opacity="0.45" />
      <ellipse cx="91" cy="77" rx="6.5" ry="3.6" fill="#f28482" opacity="0.45" />

      <!-- Eyes by expression -->
      <g v-if="(expression || npc.mood) === 'happy'">
        <path d="M48 68 Q55 61 62 68" fill="none" stroke="#231610" stroke-width="3.2" stroke-linecap="round" />
        <path d="M78 68 Q85 61 92 68" fill="none" stroke="#231610" stroke-width="3.2" stroke-linecap="round" />
      </g>
      <g v-else>
        <ellipse cx="55" cy="68" rx="5.5" :ry="(expression || npc.mood) === 'surprised' ? 7 : 6" fill="#231610" />
        <ellipse cx="85" cy="68" rx="5.5" :ry="(expression || npc.mood) === 'surprised' ? 7 : 6" fill="#231610" />
        <circle cx="53" cy="65.5" r="2.1" fill="#ffffff" />
        <circle cx="83" cy="65.5" r="2.1" fill="#ffffff" />
        <circle cx="57" cy="70.5" r="1.2" :fill="npc.accentColor" />
        <circle cx="87" cy="70.5" r="1.2" :fill="npc.accentColor" />
      </g>

      <!-- Eyebrows -->
      <g v-if="(expression || npc.mood) === 'serious'">
        <line x1="47" y1="57" x2="62" y2="60" stroke="#2d1a10" stroke-width="2.6" stroke-linecap="round" />
        <line x1="93" y1="57" x2="78" y2="60" stroke="#2d1a10" stroke-width="2.6" stroke-linecap="round" />
      </g>
      <g v-else>
        <path d="M47 58 Q55 54 62 57" fill="none" stroke="#2d1a10" stroke-width="2.2" stroke-linecap="round" />
        <path d="M78 57 Q85 54 93 58" fill="none" stroke="#2d1a10" stroke-width="2.2" stroke-linecap="round" />
      </g>

      <!-- Mouth -->
      <path
        v-if="(expression || npc.mood) === 'happy'"
        d="M61 84 Q70 93 79 84"
        fill="none"
        stroke="#7b2d26"
        stroke-width="2.6"
        stroke-linecap="round"
      />
      <circle
        v-else-if="(expression || npc.mood) === 'surprised'"
        cx="70"
        cy="86"
        r="4"
        fill="#b55d52"
      />
      <line
        v-else-if="(expression || npc.mood) === 'serious'"
        x1="62"
        y1="86"
        x2="78"
        y2="85"
        stroke="#5a2e22"
        stroke-width="2.5"
        stroke-linecap="round"
      />
      <path
        v-else
        d="M63 85 Q70 89 77 85"
        fill="none"
        stroke="#7b2d26"
        stroke-width="2.2"
        stroke-linecap="round"
      />
    </svg>
  </div>
</template>

<style scoped>
.town-portrait-frame {
  flex: 0 0 auto;
  overflow: hidden;
  border-radius: 12px;
  border: 3px solid #d4a353;
  background: #f5e6c8;
  box-shadow: inset 0 0 12px rgba(58, 34, 18, 0.2), 0 6px 14px rgba(0, 0, 0, 0.35);
}

.town-portrait-img,
.town-portrait-svg {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
</style>

<script setup lang="ts">
export type GameGlyphName =
  | 'd20'
  | 'sword'
  | 'shield'
  | 'spell'
  | 'heal'
  | 'boots'
  | 'compass'
  | 'scroll'
  | 'sparkle'
  | 'quill'
  | 'cards'
  | 'hourglass'
  | 'backpack'
  | 'coin'
  | 'heart'
  | 'eye'
  | 'passport'
  | 'crown'
  | 'cleanse'
  | 'buff'
  | 'map-pin'
  | 'party'
  | 'silhouette'

withDefaults(defineProps<{
  name: GameGlyphName | string
  size?: number
}>(), {
  size: 16,
})
</script>

<template>
  <svg
    class="df-game-glyph"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.65"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <template v-if="name === 'd20'">
      <polygon points="12,2 21,7 21,17 12,22 3,17 3,7" fill="currentColor" fill-opacity="0.16" />
      <polygon points="12,5.2 17.4,14.6 6.6,14.6" />
      <path d="M12 2v3.2M3 7l3.6 7.6M21 7l-3.6 7.6M12 22l-5.4-7.4M12 22l5.4-7.4" />
    </template>
    <template v-else-if="name === 'sword'">
      <path d="M19 4l-9 9M15 4h4v4M6 14l4 4M4 20l4-4" />
      <path d="M10.2 12.8l-2-2 2.4-2.4" />
      <path d="M5 4l5.2 5.2M14 14l5 5" stroke-opacity="0.72" />
    </template>
    <template v-else-if="name === 'shield'">
      <path d="M12 3l7 3v5c0 4.6-3 8.4-7 10-4-1.6-7-5.4-7-10V6l7-3z" fill="currentColor" fill-opacity="0.18" />
      <path d="M12 7.5v9M8.5 11h7" />
    </template>
    <template v-else-if="name === 'spell'">
      <path d="M12 3c2.6 3.5 5 5.9 5 9.6a5 5 0 1 1-10 0C7 8.9 9.4 6.5 12 3z" fill="currentColor" fill-opacity="0.2" />
      <path d="M12 11.2c1.2 1.4 2 2.5 2 3.8a2 2 0 1 1-4 0c0-1.3.8-2.4 2-3.8z" />
    </template>
    <template v-else-if="name === 'heal'">
      <path d="M9 3h6M10 3v4l-4.4 7.3A4 4 0 0 0 9 20.5h6a4 4 0 0 0 3.4-6.2L14 7V3" fill="currentColor" fill-opacity="0.18" />
      <path d="M7.5 14h9M12 11.5v5M9.5 14h5" />
    </template>
    <template v-else-if="name === 'boots'">
      <path d="M5 17c2-1 4-1.2 6-4.2l3-5.8 4 2-2 5c-1 2.4-3 4.8-7 4.8H5z" fill="currentColor" fill-opacity="0.18" />
      <path d="M4 20h16" />
    </template>
    <template v-else-if="name === 'compass'">
      <circle cx="12" cy="12" r="9" fill="currentColor" fill-opacity="0.12" />
      <polygon points="12,5.5 14.3,12 12,18.5 9.7,12" fill="currentColor" fill-opacity="0.26" />
      <circle cx="12" cy="12" r="1.1" fill="currentColor" />
    </template>
    <template v-else-if="name === 'scroll'">
      <path d="M6 4h11a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z" fill="currentColor" fill-opacity="0.14" />
      <path d="M8.5 8.5h7M8.5 12h7M8.5 15.5h4.2" />
    </template>
    <template v-else-if="name === 'sparkle'">
      <path d="M12 2.5l2.3 6.2L20.5 11l-6.2 2.3L12 19.5l-2.3-6.2L3.5 11l6.2-2.3L12 2.5z" fill="currentColor" fill-opacity="0.22" />
      <path d="M18.5 4.5v2.5M17.25 5.75h2.5" />
    </template>
    <template v-else-if="name === 'quill'">
      <path d="M4 20l5-2 10.2-10.2a2.2 2.2 0 0 0-3.1-3.1L6 14.9 4 20z" fill="currentColor" fill-opacity="0.18" />
      <path d="M13 7l4 4" />
    </template>
    <template v-else-if="name === 'cards'">
      <rect x="4" y="3" width="12" height="16" rx="2" fill="currentColor" fill-opacity="0.16" />
      <path d="M8 21h10a2 2 0 0 0 2-2V7" />
      <circle cx="10" cy="9" r="2.1" />
      <path d="M7.2 14.8c.7-1.4 4.9-1.4 5.6 0" />
    </template>
    <template v-else-if="name === 'hourglass'">
      <path d="M6 3.5h12M6 20.5h12M8 3.5v3a4 4 0 0 0 4 4 4 4 0 0 0 4-4v-3M8 20.5v-3a4 4 0 0 1 4-4 4 4 0 0 1 4 4v3" fill="currentColor" fill-opacity="0.16" />
    </template>
    <template v-else-if="name === 'backpack'">
      <path d="M5 10h14v9a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-9z" fill="currentColor" fill-opacity="0.15" />
      <path d="M8.5 10V7a3.5 3.5 0 0 1 7 0v3M9 14.5h6" />
    </template>
    <template v-else-if="name === 'coin'">
      <circle cx="12" cy="12" r="8.5" fill="currentColor" fill-opacity="0.18" />
      <path d="M12 7.5v9M9.5 10.2c0-1.1 1.1-1.7 2.5-1.7s2.5.6 2.5 1.7c0 1.9-5 1.4-5 3.4 0 1.1 1.1 1.9 2.5 1.9s2.5-.7 2.5-1.9" />
    </template>
    <template v-else-if="name === 'heart'">
      <path d="M12 20.2s-7.4-4.7-8.8-9.2C2.1 7.8 4.5 5 7.5 5c1.9 0 3.5 1 4.5 2.5C13 6 14.6 5 16.5 5c3 0 5.4 2.8 4.3 6-1.4 4.5-8.8 9.2-8.8 9.2z" fill="currentColor" fill-opacity="0.22" />
    </template>
    <template v-else-if="name === 'eye'">
      <path d="M2.5 12s3.6-6 9.5-6 9.5 6 9.5 6-3.6 6-9.5 6-9.5-6-9.5-6z" fill="currentColor" fill-opacity="0.14" />
      <circle cx="12" cy="12" r="2.8" fill="currentColor" fill-opacity="0.28" />
    </template>
    <template v-else-if="name === 'passport'">
      <rect x="5" y="3" width="14" height="18" rx="2.2" fill="currentColor" fill-opacity="0.15" />
      <circle cx="12" cy="10.5" r="3" />
      <path d="M8.5 17h7" />
    </template>
    <template v-else-if="name === 'crown'">
      <path d="M3.5 17.5L5.5 7.5l4.2 3.8L12 5.5l2.3 5.8 4.2-3.8 2 10H3.5z" fill="currentColor" fill-opacity="0.2" />
    </template>
    <template v-else-if="name === 'cleanse'">
      <circle cx="12" cy="12" r="8" fill="currentColor" fill-opacity="0.14" />
      <path d="M12 7v10M7 12h10" />
    </template>
    <template v-else-if="name === 'buff'">
      <path d="M12 4l6 6h-4v10h-4V10H6l6-6z" fill="currentColor" fill-opacity="0.2" />
    </template>
    <template v-else-if="name === 'map-pin'">
      <path d="M12 21s-6.5-5-6.5-10.5a6.5 6.5 0 1 1 13 0C18.5 16 12 21 12 21z" fill="currentColor" fill-opacity="0.18" />
      <circle cx="12" cy="10.5" r="2.2" />
    </template>
    <template v-else-if="name === 'party'">
      <circle cx="9" cy="8" r="3" fill="currentColor" fill-opacity="0.18" />
      <path d="M3.5 19.5c.8-3.4 4.7-4.5 5.5-4.5s4.7 1.1 5.5 4.5" />
      <circle cx="16.8" cy="9.5" r="2.3" />
      <path d="M15.5 15.2c1.8.3 4.2 1.4 5 4.3" />
    </template>
    <template v-else-if="name === 'silhouette'">
      <circle cx="12" cy="8.2" r="3.6" fill="currentColor" fill-opacity="0.2" />
      <path d="M5 20.2c1.2-4.5 12.8-4.5 14 0" fill="currentColor" fill-opacity="0.15" />
    </template>
    <template v-else>
      <circle cx="12" cy="12" r="8" fill="currentColor" fill-opacity="0.14" />
      <circle cx="12" cy="12" r="2.2" fill="currentColor" />
    </template>
  </svg>
</template>

<style scoped>
.df-game-glyph {
  display: inline-block;
  flex: none;
  vertical-align: middle;
}
</style>

<script setup lang="ts">
export type TownIconName =
  | 'home'
  | 'seed'
  | 'scroll'
  | 'users'
  | 'back'
  | 'sparkles'
  | 'menu'
  | 'coin'
  | 'stamina'
  | 'sun'
  | 'rain'
  | 'moon'
  | 'pause'
  | 'play'
  | 'fast'
  | 'hoe'
  | 'watercan'
  | 'wheat'
  | 'berry'
  | 'scythe'
  | 'fence'
  | 'barrel'
  | 'lamp'
  | 'pot'
  | 'stall'
  | 'hammer'
  | 'bag'
  | 'market'
  | 'mail'
  | 'mine'
  | 'fish'
  | 'craft'
  | 'trophy'
  | 'heart'
  | 'speaker'
  | 'gift'
  | 'save'
  | 'map'
  | 'book'
  | 'card'
  | 'share'
  | 'bolt'
  | 'star'
  | 'bread'
  | 'ale'
  | 'ore'
  | 'wood'
  | 'crystal'
  | 'ingot'
  | 'dish'
  | 'close'
  | 'dice'
  | 'pin'

withDefaults(
  defineProps<{
    name: TownIconName | string
    size?: number
  }>(),
  { size: 16 },
)
</script>

<template>
  <svg
    class="town-icon"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="2"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <!-- Home / Homestead -->
    <template v-if="name === 'home'">
      <path d="M3 10.5L12 3l9 7.5" />
      <path d="M5 9.5V20h14V9.5" />
      <path d="M9.5 20v-6h5v6" />
    </template>

    <!-- Seed / Sprout -->
    <template v-else-if="name === 'seed'">
      <path d="M12 21v-9" />
      <path d="M12 12c0-4.5 3.5-7 8-7 0 4.5-2.5 7-8 7Z" />
      <path d="M12 14c0-3.5-3-6-7-6 0 3.5 2 6 7 6Z" />
    </template>

    <!-- Scroll / Saves / Contract -->
    <template v-else-if="name === 'scroll'">
      <path d="M8 4h10a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2Z" />
      <path d="M8 9h8M8 13h8M8 17h5" />
    </template>

    <!-- Users / Residents -->
    <template v-else-if="name === 'users'">
      <circle cx="9" cy="8" r="3.5" />
      <path d="M3 20c0-3.5 2.7-6 6-6s6 2.5 6 6" />
      <circle cx="17" cy="9" r="2.5" />
      <path d="M15.5 14.2c2.8.5 5 2.6 5.5 5.8" />
    </template>

    <!-- Back arrow / arrow-left -->
    <template v-else-if="name === 'back' || name === 'arrow-left'">
      <path d="M19 12H5" />
      <path d="M11 6l-6 6 6 6" />
    </template>

    <!-- Sparkles / Decor -->
    <template v-else-if="name === 'sparkles'">
      <path d="M12 3l2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2L12 3Z" />
    </template>

    <!-- Menu -->
    <template v-else-if="name === 'menu'">
      <path d="M4 6h16M4 12h16M4 18h16" />
    </template>

    <!-- Coin / Gold -->
    <template v-else-if="name === 'coin'">
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7.5v9M9.5 10c0-1 1-1.5 2.5-1.5s2.5.6 2.5 1.5-1 1.5-2.5 2-2.5.8-2.5 2 1 1.5 2.5 1.5 2.5-.6 2.5-1.5" />
    </template>

    <!-- Stamina / Bolt -->
    <template v-else-if="name === 'stamina' || name === 'bolt'">
      <path d="M13 2L4.5 13.5H12L11 22l8.5-11.5H12L13 2Z" />
    </template>

    <!-- Sun -->
    <template v-else-if="name === 'sun'">
      <circle cx="12" cy="12" r="4.2" />
      <path d="M12 2.5v2.5M12 19v2.5M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M2.5 12H5M19 12h2.5M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8" />
    </template>

    <!-- Rain -->
    <template v-else-if="name === 'rain'">
      <path d="M6.5 15h11a4 4 0 0 0 .5-7.9A5.5 5.5 0 0 0 7.2 6.5 3.8 3.8 0 0 0 6.5 15Z" />
      <path d="M8.5 18l-1 3M12.5 18l-1 3M16.5 18l-1 3" />
    </template>

    <!-- Moon / Sleep -->
    <template v-else-if="name === 'moon'">
      <path d="M19.5 14.5A7.5 7.5 0 0 1 9.5 4.5a7.5 7.5 0 1 0 10 10Z" />
    </template>

    <!-- Pause / Play / Fast -->
    <template v-else-if="name === 'pause'">
      <path d="M8 5v14M16 5v14" />
    </template>
    <template v-else-if="name === 'play'">
      <path d="M7 5l12 7-12 7V5Z" />
    </template>
    <template v-else-if="name === 'fast'">
      <path d="M4 6l7 6-7 6V6ZM13 6l7 6-7 6V6Z" />
    </template>

    <!-- Hoe -->
    <template v-else-if="name === 'hoe'">
      <path d="M5 19L16 8" />
      <path d="M13 5l6 6-3 2-3-3" />
    </template>

    <!-- Watercan -->
    <template v-else-if="name === 'watercan'">
      <path d="M12 3.5C12 3.5 6 10.5 6 14.5a6 6 0 0 0 12 0C18 10.5 12 3.5 12 3.5Z" />
      <path d="M9.5 15a2.5 2.5 0 0 0 2.5 2.5" />
    </template>

    <!-- Wheat -->
    <template v-else-if="name === 'wheat'">
      <path d="M12 21V5" />
      <path d="M12 16c-3 0-4.5-1.5-4.5-3.5C10 12.5 12 14 12 16Z" />
      <path d="M12 13c3 0 4.5-1.5 4.5-3.5C14 9.5 12 11 12 13Z" />
      <path d="M12 10c-3 0-4.5-1.5-4.5-3.5C10 6.5 12 8 12 10Z" />
    </template>

    <!-- Berry -->
    <template v-else-if="name === 'berry'">
      <circle cx="9.5" cy="14" r="3.5" />
      <circle cx="15" cy="14.5" r="3.5" />
      <circle cx="12.2" cy="9.5" r="3.2" />
      <path d="M12 6V3.5M12 4.5l3-1.5" />
    </template>

    <!-- Scythe / Harvest -->
    <template v-else-if="name === 'scythe'">
      <path d="M6 20L15 7" />
      <path d="M15 7C12 4.5 7.5 4.5 4.5 7.5c2.5 0 5.5 1 7.5 2.5" />
    </template>

    <!-- Fence -->
    <template v-else-if="name === 'fence'">
      <path d="M6 5v15M12 5v15M18 5v15" />
      <path d="M3 10h18M3 16h18" />
    </template>

    <!-- Barrel / Ale -->
    <template v-else-if="name === 'barrel' || name === 'ale'">
      <path d="M7 4h10c1.8 4 1.8 12 0 16H7c-1.8-4-1.8-12 0-16Z" />
      <path d="M6 9h12M6 15h12" />
    </template>

    <!-- Lamp -->
    <template v-else-if="name === 'lamp'">
      <path d="M12 3v3M8 6h8l1 8H7l1-8Z" />
      <path d="M12 14v7M9 21h6" />
    </template>

    <!-- Flower Pot -->
    <template v-else-if="name === 'pot'">
      <path d="M7 13h10l-1.5 7h-7L7 13Z" />
      <path d="M12 13V8" />
      <circle cx="12" cy="6.5" r="2" />
      <circle cx="9" cy="8.5" r="1.5" />
      <circle cx="15" cy="8.5" r="1.5" />
    </template>

    <!-- Shop Stall -->
    <template v-else-if="name === 'stall'">
      <path d="M4 9l2-5h12l2 5" />
      <path d="M4 9a2.5 2.5 0 0 0 4 0 2.5 2.5 0 0 0 4 0 2.5 2.5 0 0 0 4 0 2.5 2.5 0 0 0 4 0" />
      <path d="M5 11v9h14v-9M5 15h14" />
    </template>

    <!-- Hammer / Craft / Build -->
    <template v-else-if="name === 'hammer' || name === 'craft'">
      <path d="M14 4l6 6-3 3-6-6 3-3Z" />
      <path d="M12.5 8.5L5 16a2 2 0 0 0 3 3l7.5-7.5" />
    </template>

    <!-- Bag -->
    <template v-else-if="name === 'bag'">
      <path d="M6 9h12l1 11H5L6 9Z" />
      <path d="M9 9V6.5a3 3 0 0 1 6 0V9" />
    </template>

    <!-- Market -->
    <template v-else-if="name === 'market'">
      <path d="M4 18l5-6 4 3 7-8" />
      <path d="M16 7h4v4" />
      <path d="M4 20h16" />
    </template>

    <!-- Mail -->
    <template v-else-if="name === 'mail'">
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="M4 7l8 6 8-6" />
    </template>

    <!-- Mine / Ore -->
    <template v-else-if="name === 'mine' || name === 'ore'">
      <path d="M5 19L15 9" />
      <path d="M11 4c4 0 8 4 8 8" />
      <path d="M15 9l4-4" />
    </template>

    <!-- Fish -->
    <template v-else-if="name === 'fish'">
      <path d="M4 12s3.5-5 9-5 7 5 7 5-1.5 5-7 5-9-5-9-5Z" />
      <path d="M4 12l-2-3v6l2-3Z" />
      <circle cx="15.5" cy="11" r="0.8" fill="currentColor" />
    </template>

    <!-- Trophy -->
    <template v-else-if="name === 'trophy'">
      <path d="M7 4h10v5a5 5 0 0 1-10 0V4Z" />
      <path d="M7 6H4v2a3 3 0 0 0 3 3M17 6h3v2a3 3 0 0 1-3 3" />
      <path d="M12 14v5M8 20h8" />
    </template>

    <!-- Heart / Bond -->
    <template v-else-if="name === 'heart'">
      <path d="M12 20s-7-4.5-8.5-9A4.8 4.8 0 0 1 12 6.8 4.8 4.8 0 0 1 20.5 11C19 15.5 12 20 12 20Z" />
    </template>

    <!-- Speaker / TTS -->
    <template v-else-if="name === 'speaker'">
      <path d="M5 9.5h4l5-4v13l-5-4H5v-5Z" />
      <path d="M17.5 9a4 4 0 0 1 0 6M20 6.5a7.5 7.5 0 0 1 0 11" />
    </template>

    <!-- Gift -->
    <template v-else-if="name === 'gift'">
      <rect x="4" y="9" width="16" height="11" rx="1.5" />
      <path d="M12 9v11M4 13h16" />
      <path d="M12 9C12 6.5 9.5 5 8 6.5S9.5 9 12 9Zm0 0c0-2.5 2.5-4 4-2.5S14.5 9 12 9Z" />
    </template>

    <!-- Save -->
    <template v-else-if="name === 'save'">
      <path d="M5 4h11l3 3v13H5V4Z" />
      <path d="M8 4v5h7V4M8 20v-6h8v6" />
    </template>

    <!-- Map -->
    <template v-else-if="name === 'map'">
      <path d="M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2V6Z" />
      <path d="M9 4v14M15 6v14" />
    </template>

    <!-- Book -->
    <template v-else-if="name === 'book'">
      <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v16H6.5A2.5 2.5 0 0 0 4 21V5.5Z" />
      <path d="M8 7h8M8 11h6" />
    </template>

    <!-- Card -->
    <template v-else-if="name === 'card'">
      <rect x="4" y="3" width="16" height="18" rx="2" />
      <circle cx="12" cy="10" r="2.5" />
      <path d="M8 17c.8-2 2.2-3 4-3s3.2 1 4 3" />
    </template>

    <!-- Share -->
    <template v-else-if="name === 'share'">
      <circle cx="18" cy="5.5" r="2.5" />
      <circle cx="6" cy="12" r="2.5" />
      <circle cx="18" cy="18.5" r="2.5" />
      <path d="M8.3 10.8l7.4-4.1M8.3 13.2l7.4 4.1" />
    </template>

    <!-- Star / Reputation -->
    <template v-else-if="name === 'star'">
      <path d="M12 3l2.7 5.5 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.8 1-6.1-4.4-4.3 6.1-.9L12 3Z" />
    </template>

    <!-- Bread / Dish -->
    <template v-else-if="name === 'bread' || name === 'dish'">
      <path d="M4 14c0-4 3.5-7 8-7s8 3 8 7v3a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-3Z" />
      <path d="M9 10l-1 3M13 9.5l-1 3.5M16.5 11l-.8 2.5" />
    </template>

    <!-- Wood -->
    <template v-else-if="name === 'wood'">
      <rect x="3" y="8" width="18" height="8" rx="3" />
      <ellipse cx="18" cy="12" rx="1.8" ry="3.8" />
      <path d="M7 11h6M9 14h4" />
    </template>

    <!-- Crystal -->
    <template v-else-if="name === 'crystal'">
      <path d="M12 2l6 6-6 14-6-14 6-6Z" />
      <path d="M6 8h12M12 2v20" />
    </template>

    <!-- Ingot -->
    <template v-else-if="name === 'ingot'">
      <path d="M5 16l2.5-7h9L19 16H5Z" />
      <path d="M8.5 12h7" />
    </template>

    <!-- Dice -->
    <template v-else-if="name === 'dice'">
      <rect x="4" y="4" width="16" height="16" rx="3" />
      <circle cx="9" cy="9" r="1" fill="currentColor" />
      <circle cx="15" cy="9" r="1" fill="currentColor" />
      <circle cx="12" cy="12" r="1" fill="currentColor" />
      <circle cx="9" cy="15" r="1" fill="currentColor" />
      <circle cx="15" cy="15" r="1" fill="currentColor" />
    </template>

    <!-- Pin -->
    <template v-else-if="name === 'pin'">
      <path d="M12 21s-6-5.2-6-10a6 6 0 1 1 12 0c0 4.8-6 10-6 10Z" />
      <circle cx="12" cy="11" r="2" />
    </template>

    <!-- Step forward -->
    <template v-else-if="name === 'step-forward'">
      <path d="M5 5l10 7-10 7V5Z" />
      <path d="M19 5v14" />
    </template>

    <!-- Zoom in / out -->
    <template v-else-if="name === 'zoom-in'">
      <circle cx="11" cy="11" r="7" />
      <path d="M21 21l-4.3-4.3M11 8v6M8 11h6" />
    </template>
    <template v-else-if="name === 'zoom-out'">
      <circle cx="11" cy="11" r="7" />
      <path d="M21 21l-4.3-4.3M8 11h6" />
    </template>

    <!-- Compass -->
    <template v-else-if="name === 'compass'">
      <circle cx="12" cy="12" r="9" />
      <polygon points="15.5 8.5 13.5 13.5 8.5 15.5 10.5 10.5 15.5 8.5" />
    </template>

    <!-- Plus -->
    <template v-else-if="name === 'plus'">
      <path d="M12 5v14M5 12h14" />
    </template>

    <!-- Message / Dialogue -->
    <template v-else-if="name === 'message'">
      <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1.2-4.6A8 8 0 1 1 21 12Z" />
    </template>

    <!-- Chevron down -->
    <template v-else-if="name === 'chevron-down'">
      <path d="M6 9l6 6 6-6" />
    </template>

    <!-- Trash / Delete -->
    <template v-else-if="name === 'trash'">
      <path d="M3 6h18" />
      <path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2" />
      <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
      <path d="M10 11v6M14 11v6" />
    </template>

    <!-- Sliders / Customize -->
    <template v-else-if="name === 'sliders'">
      <path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3" />
      <path d="M1 14h6M9 8h6M17 16h6" />
    </template>

    <!-- Close -->
    <template v-else-if="name === 'close'">
      <path d="M6 6l12 12M18 6L6 18" />
    </template>

    <!-- Default dot -->
    <template v-else>
      <circle cx="12" cy="12" r="5" />
    </template>
  </svg>
</template>

<style scoped>
.town-icon {
  display: inline-block;
  flex: 0 0 auto;
  vertical-align: middle;
}
</style>

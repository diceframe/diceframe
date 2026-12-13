<script setup lang="ts">
import { computed } from 'vue'
import { useTheme } from '@/composables/useTheme'
import { medallionUrl, type MedallionId } from '@/lib/medallions'

const props = withDefaults(defineProps<{
  name: MedallionId
  size?: number
  active?: boolean
}>(), {
  size: 36,
  active: false,
})

const { iconStyle } = useTheme()
const isPainterly = computed(() => iconStyle.value === 'painterly')
const sizePx = computed(() => `${props.size}px`)
</script>

<template>
  <span
    class="df-medallion-icon"
    :class="{ 'is-painterly': isPainterly, 'is-etched': !isPainterly, 'is-active': active }"
    :style="{ width: sizePx, height: sizePx }"
    aria-hidden="true"
  >
    <img
      v-if="isPainterly"
      :src="medallionUrl(name)"
      alt=""
      :width="size"
      :height="size"
      class="df-medallion-icon__img"
    />
    <svg
      v-else
      viewBox="0 0 48 48"
      fill="none"
      class="df-medallion-icon__svg"
      focusable="false"
    >
      <!-- Outer precision bezel & cardinal ticks -->
      <circle cx="24" cy="24" r="22" class="df-m-ring-outer" />
      <circle cx="24" cy="24" r="18.2" class="df-m-ring-inner" />
      <path d="M24 1.5 L25.6 4.2 L24 6 L22.4 4.2 Z M24 46.5 L25.6 43.8 L24 42 L22.4 43.8 Z M1.5 24 L4.2 22.4 L6 24 L4.2 25.6 Z M46.5 24 L43.8 22.4 L42 24 L43.8 25.6 Z" class="df-m-fill-muted" />

      <!-- Character: universal faceted identity emblem (genre-neutral) -->
      <template v-if="name === 'character'">
        <circle cx="24" cy="18.5" r="4.6" class="df-m-fill" />
        <path d="M14.5 33.5 C15.4 27.6 19.2 24.8 24 24.8 C28.8 24.8 32.6 27.6 33.5 33.5" class="df-m-stroke-strong" stroke-linecap="round" />
        <path d="M18.5 33.5 H29.5" class="df-m-stroke-soft" stroke-linecap="round" />
        <path d="M24 9.5 L25.3 11.8 L24 13.2 L22.7 11.8 Z" class="df-m-accent-dot" />
      </template>

      <!-- Party: three linked constellation nodes -->
      <template v-else-if="name === 'party'">
        <path d="M24 15.5 L15.5 29.5 L32.5 29.5 Z" class="df-m-stroke-soft" stroke-linejoin="round" />
        <circle cx="24" cy="15.5" r="4.2" class="df-m-fill" />
        <circle cx="15.5" cy="29.5" r="3.6" class="df-m-fill-soft" />
        <circle cx="32.5" cy="29.5" r="3.6" class="df-m-fill-soft" />
        <circle cx="24" cy="24.5" r="1.6" class="df-m-accent-dot" />
      </template>

      <!-- Scene: precision 8-point cartographer's compass -->
      <template v-else-if="name === 'scene'">
        <circle cx="24" cy="24" r="11.5" class="df-m-stroke-soft" stroke-dasharray="2.2 2.4" />
        <path d="M24 11 L26.9 21.1 L37 24 L26.9 26.9 L24 37 L21.1 26.9 L11 24 L21.1 21.1 Z" class="df-m-fill" />
        <path d="M24 15.5 L25.6 22.4 L32.5 24 L25.6 25.6 L24 32.5 L22.4 25.6 L15.5 24 L22.4 22.4 Z" class="df-m-cutout" />
        <circle cx="24" cy="24" r="2.2" class="df-m-accent-dot" />
      </template>

      <!-- GM / Host: celestial astrolabe & balance hourglass -->
      <template v-else-if="name === 'gm'">
        <ellipse cx="24" cy="24" rx="13" ry="6.2" transform="rotate(-26 24 24)" class="df-m-stroke-soft" />
        <ellipse cx="24" cy="24" rx="13" ry="6.2" transform="rotate(26 24 24)" class="df-m-stroke-soft" />
        <path d="M18.5 14 H29.5 L25 24 L29.5 34 H18.5 L23 24 Z" class="df-m-fill" stroke-linejoin="round" />
        <circle cx="24" cy="24" r="1.9" class="df-m-accent-dot" />
      </template>

      <!-- Dice / Action: faceted polyhedral prism -->
      <template v-else-if="name === 'dice'">
        <polygon points="24,11 35,17.5 35,30.5 24,37 13,30.5 13,17.5" class="df-m-fill-soft" />
        <polygon points="24,11 35,17.5 35,30.5 24,37 13,30.5 13,17.5" class="df-m-stroke-strong" stroke-linejoin="round" />
        <polygon points="24,17 30.5,28.5 17.5,28.5" class="df-m-fill" />
        <path d="M24 11 V17 M35 17.5 L30.5 28.5 M13 17.5 L17.5 28.5 M24 37 L30.5 28.5 M24 37 L17.5 28.5" class="df-m-stroke-soft" />
      </template>

      <!-- Explore: precision optical lens & horizon reticle -->
      <template v-else-if="name === 'explore'">
        <circle cx="24" cy="24" r="10.5" class="df-m-stroke-strong" />
        <circle cx="24" cy="24" r="4.8" class="df-m-fill" />
        <path d="M24 10 V14.5 M24 33.5 V38 M10 24 H14.5 M33.5 24 H38" class="df-m-stroke-soft" stroke-linecap="round" />
        <circle cx="25.6" cy="22.4" r="1.3" class="df-m-cutout" />
      </template>

      <!-- Talk: dialogue crest with spark -->
      <template v-else-if="name === 'talk'">
        <path d="M13.5 16.5 H34.5 C35.6 16.5 36.5 17.4 36.5 18.5 V28.5 C36.5 29.6 35.6 30.5 34.5 30.5 H23 L17 35.5 V30.5 H13.5 C12.4 30.5 11.5 29.6 11.5 28.5 V18.5 C11.5 17.4 12.4 16.5 13.5 16.5 Z" class="df-m-fill-soft" />
        <path d="M13.5 16.5 H34.5 C35.6 16.5 36.5 17.4 36.5 18.5 V28.5 C36.5 29.6 35.6 30.5 34.5 30.5 H23 L17 35.5 V30.5 H13.5 C12.4 30.5 11.5 29.6 11.5 28.5 V18.5 C11.5 17.4 12.4 16.5 13.5 16.5 Z" class="df-m-stroke-strong" stroke-linejoin="round" />
        <path d="M17.5 21.8 H30.5 M17.5 25.8 H26" class="df-m-stroke-strong" stroke-linecap="round" />
      </template>

      <!-- Combat / Tension: abstract crossed kinetic blades & spark (genre-neutral) -->
      <template v-else>
        <path d="M14.5 14.5 L33.5 33.5 M33.5 14.5 L14.5 33.5" class="df-m-stroke-strong" stroke-linecap="round" />
        <path d="M24 13 L26.8 21.2 L35 24 L26.8 26.8 L24 35 L21.2 26.8 L13 24 L21.2 21.2 Z" class="df-m-fill" />
        <circle cx="24" cy="24" r="2.2" class="df-m-cutout" />
      </template>
    </svg>
  </span>
</template>

<style scoped>
.df-medallion-icon {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  flex: none;
}

.df-medallion-icon__img {
  width: 100%;
  height: 100%;
  border-radius: 50%;
  object-fit: cover;
  display: block;
  box-shadow: 0 3px 8px rgba(0, 0, 0, 0.42);
}

.df-medallion-icon.is-etched {
  background: radial-gradient(
    circle at 34% 26%,
    color-mix(in srgb, var(--df-accent) 18%, var(--df-surface-3)),
    color-mix(in srgb, var(--df-surface-1) 92%, var(--df-canvas)) 72%
  );
  box-shadow:
    inset 0 1px 0 color-mix(in srgb, var(--df-accent-strong) 34%, transparent),
    inset 0 -2px 5px rgba(0, 0, 0, 0.36),
    0 3px 9px rgba(0, 0, 0, 0.32);
}

.df-medallion-icon.is-etched.is-active {
  background: radial-gradient(
    circle at 34% 26%,
    color-mix(in srgb, var(--df-accent) 34%, var(--df-surface-3)),
    color-mix(in srgb, var(--df-accent) 10%, var(--df-surface-1)) 76%
  );
  box-shadow:
    inset 0 1px 0 color-mix(in srgb, var(--df-accent-strong) 56%, #fff),
    0 0 12px color-mix(in srgb, var(--df-accent) 38%, transparent);
}

.df-medallion-icon__svg {
  width: 100%;
  height: 100%;
  display: block;
}

.df-m-ring-outer {
  stroke: color-mix(in srgb, var(--df-accent) 68%, var(--df-border));
  stroke-width: 1.8;
}

.df-medallion-icon.is-active .df-m-ring-outer {
  stroke: var(--df-accent-strong);
}

.df-m-ring-inner {
  stroke: color-mix(in srgb, var(--df-accent) 26%, transparent);
  stroke-width: 0.9;
}

.df-m-fill {
  fill: color-mix(in srgb, var(--df-accent-strong) 88%, var(--df-text));
}

.df-m-fill-soft {
  fill: color-mix(in srgb, var(--df-accent) 24%, transparent);
}

.df-m-fill-muted {
  fill: color-mix(in srgb, var(--df-accent) 56%, var(--df-border));
}

.df-m-stroke-strong {
  stroke: color-mix(in srgb, var(--df-accent-strong) 90%, var(--df-text));
  stroke-width: 2.1;
}

.df-m-stroke-soft {
  stroke: color-mix(in srgb, var(--df-accent) 58%, var(--df-text-muted));
  stroke-width: 1.3;
}

.df-m-accent-dot {
  fill: var(--df-accent-strong);
}

.df-m-cutout {
  fill: var(--df-surface-1);
}
</style>

<script setup lang="ts">
import type { ThemeMode } from '@/lib/theme'

defineProps<{
  playBackdropUrl: string
  mode: ThemeMode
}>()
</script>

<template>
  <!-- Atmospheric Scene Backdrop -->
  <div class="pointer-events-none fixed inset-0 z-0 overflow-hidden">
    <div class="absolute inset-0 bg-cover bg-center scale-[1.03]" :class="mode === 'dark' ? 'opacity-[0.30]' : 'opacity-[0.20]'" :style="{ backgroundImage: `url('${playBackdropUrl}')` }" />
    <div
      class="absolute inset-0"
      :style="mode === 'dark'
        ? 'background: var(--play-backdrop-scrim-dark);'
        : 'background: var(--play-backdrop-scrim-light);'"
    />
  </div>
</template>

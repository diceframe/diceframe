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
        ? 'background: radial-gradient(ellipse 75% 45% at 50% 0%, var(--accent-glow), transparent 60%), linear-gradient(180deg, rgba(8,11,19,0.40) 0%, rgba(8,11,19,0.74) 52%, rgba(8,11,19,0.88) 100%);'
        : 'background: linear-gradient(180deg, rgba(243,241,235,0.46) 0%, rgba(243,241,235,0.78) 100%);'"
    />
  </div>
</template>

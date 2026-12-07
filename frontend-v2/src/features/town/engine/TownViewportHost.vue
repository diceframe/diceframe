<script setup lang="ts">
/**
 * TownViewportHost: Renders our clean-room Three.js HD-2D engine by default,
 * while retaining Classic 2D fallback solely for explicit custom uploaded 2D flat maps.
 */

import { computed, defineAsyncComponent } from 'vue'
import Hd2dCanvas from '../hd2d/Hd2dCanvas.vue'
import { useTownStore } from '../store'

const PhaserCanvas = defineAsyncComponent(() => import('./PhaserCanvas.vue'))

const store = useTownStore()

const effectiveMode = computed<'hd2d' | 'classic2d'>(() => {
  const mapUrl = store.activeTown?.mapUrl || ''
  if (mapUrl.startsWith('/api/town/custom-maps/') && !mapUrl.includes('proc-')) {
    return 'classic2d'
  }
  return 'hd2d'
})
</script>

<template>
  <div class="town-viewport-host">
    <Hd2dCanvas v-if="effectiveMode === 'hd2d'" />
    <PhaserCanvas v-else mode="play" />
  </div>
</template>

<style scoped>
.town-viewport-host {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
</style>

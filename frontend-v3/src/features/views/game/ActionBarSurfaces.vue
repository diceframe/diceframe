<script setup lang="ts">
import GameSurfaceHost from './GameSurfaceHost.vue'

defineProps<{
  gameKey: string
}>()

const emit = defineEmits<{
  updated: [response: unknown]
}>()
</script>

<template>
  <GameSurfaceHost :game-key="gameKey" surface="action_bar" @updated="emit('updated', $event)" />
</template>

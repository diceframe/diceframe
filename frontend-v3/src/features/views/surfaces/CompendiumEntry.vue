<script setup lang="ts">
import ViewSurface from '../ViewSurface.vue'
import type { ViewActionPayload, ViewSurfaceProjection } from '../types'

withDefaults(defineProps<{
  projection: ViewSurfaceProjection
  busy?: boolean
}>(), {
  busy: false,
})

const emit = defineEmits<{
  action: [payload: ViewActionPayload]
  diagnostic: [code: string]
}>()
</script>

<template>
  <article class="contents">
    <ViewSurface :projection="projection" :busy="busy" @action="emit('action', $event)" @diagnostic="emit('diagnostic', $event)" />
  </article>
</template>

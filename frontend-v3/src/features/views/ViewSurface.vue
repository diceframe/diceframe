<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import ViewNode from './ViewNode.vue'
import type { ViewActionPayload, ViewSurfaceProjection } from './types'

const props = withDefaults(defineProps<{
  projection: ViewSurfaceProjection
  busy?: boolean
}>(), {
  busy: false,
})

const emit = defineEmits<{
  action: [payload: ViewActionPayload]
  diagnostic: [code: string]
}>()

const { t } = useAppLocale()
const surface = computed(() => String(props.projection?.surface || ''))
const root = computed(() => props.projection?.root || null)
</script>

<template>
  <div
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 p-3 space-y-2"
    :data-surface="surface"
    :data-view-id="projection.view_id"
  >
    <ViewNode
      v-if="root"
      :node="root"
      :busy="busy"
      @action="emit('action', $event)"
      @diagnostic="emit('diagnostic', $event)"
    />
    <p v-else class="text-[11px] text-[var(--text-muted)]">{{ t('views.emptySurface') }}</p>
  </div>
</template>

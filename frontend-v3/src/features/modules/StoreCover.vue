<script setup lang="ts">
import { computed, ref } from 'vue'
import { BookOpen, Compass, Layers, Map as MapIcon, ScrollText, Users, Globe } from 'lucide-vue-next'
import { useStoreCover, type CoverSource } from '@/composables/useStoreCover'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  row: CoverSource
  storeId?: string
  installedUrl?: string
  backdrop?: boolean
}>()
const { t } = useAppLocale()
const root = ref<HTMLElement | null>(null)
const { image, rejectImage } = useStoreCover(root, props)
const fallback = computed(() => {
  switch (props.row.cover_kind) {
    case 'adventure': return Compass
    case 'rules': return ScrollText
    case 'world': return Globe
    case 'map': return MapIcon
    case 'characters': return Users
    case 'lorebook': return BookOpen
    default: return Layers
  }
})
</script>

<template>
  <div ref="root" class="isolate overflow-hidden bg-[var(--bg-surface-2)]" :class="backdrop ? 'absolute inset-0 pointer-events-none' : 'relative aspect-video w-full shrink-0'">
    <img
      v-if="image" :src="image" alt="" decoding="async" referrerpolicy="no-referrer"
      class="absolute inset-0 h-full w-full object-cover transition-transform duration-500 group-hover:scale-105"
      @error="rejectImage"
    >
    <div v-else data-testid="default-art" class="absolute inset-0 grid place-items-center text-[var(--accent-strong)]" :title="t('storeDefaultCover')">
      <div class="absolute inset-0 bg-gradient-to-br from-[var(--accent-soft)] via-transparent to-[var(--info-soft)]" />
      <div class="absolute aspect-square w-1/3 rotate-45 rounded-xl border border-current opacity-10" />
      <div class="absolute aspect-square w-1/4 rotate-45 rounded-lg border border-current opacity-15" />
      <component :is="fallback" class="relative h-1/4 w-auto opacity-75" :stroke-width="1.2" aria-hidden="true" />
      <span v-if="!backdrop" class="absolute bottom-2 right-3 text-[11px] text-[var(--text-muted)]">{{ t('storeDefaultCover') }}</span>
    </div>
  </div>
</template>

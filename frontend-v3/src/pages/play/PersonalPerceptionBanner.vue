<script setup lang="ts">
import { toRef } from 'vue'
import { Eye } from 'lucide-vue-next'
import type { PlayViewerQuery } from '@/api/modules/games'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { usePersonalPerception } from '@/features/play/usePersonalPerception'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  gameKey: string
  activeUserId?: string
  viewerQuery?: PlayViewerQuery
  refreshVersion?: number
  readonly?: boolean
}>(), {
  readonly: false,
})

const { t } = useAppLocale()
const { overlays, readableMode, busy, toggleReadableMode } = usePersonalPerception({
  gameKey: toRef(props, 'gameKey'),
  activeUserId: toRef(props, 'activeUserId'),
  viewerQuery: toRef(props, 'viewerQuery'),
  refreshVersion: toRef(props, 'refreshVersion'),
})
</script>

<template>
  <!-- 04-UX.md: Renders nothing when this seat has no active personal perception overlays. -->
  <section
    v-if="overlays.length"
    class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)]/35 overflow-hidden text-xs"
    data-testid="personal-perception-banner"
  >
    <div class="px-3 py-2 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
      <span class="inline-flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
        <Eye class="h-3.5 w-3.5 text-[var(--warning)]" />
        <span>{{ t('perceptionTitle') }}</span>
      </span>
      <label v-if="!readonly" class="inline-flex items-center gap-1.5 text-[11px] text-[var(--text-secondary)]">
        <span>{{ t('perceptionReadableMode') }}</span>
        <DfSwitch
          :model-value="readableMode"
          :disabled="busy"
          data-testid="perception-readable-toggle"
          @update:model-value="toggleReadableMode"
        />
      </label>
    </div>

    <div class="divide-y divide-[var(--border-subtle)]">
      <div
        v-for="ov in overlays"
        :key="ov.overlay_id"
        class="px-3 py-2 space-y-1"
        :data-testid="`perception-overlay-${ov.overlay_id}`"
      >
        <p class="text-[var(--text-primary)] leading-relaxed whitespace-pre-wrap">
          {{ readableMode && ov.reality_anchor ? ov.reality_anchor : ov.distorted_text }}
        </p>
        <p v-if="readableMode && ov.reality_anchor" class="text-[11px] text-[var(--text-muted)] italic">
          {{ t('perceptionDistortedOriginal', { text: ov.distorted_text }) }}
        </p>
      </div>
    </div>
  </section>
</template>

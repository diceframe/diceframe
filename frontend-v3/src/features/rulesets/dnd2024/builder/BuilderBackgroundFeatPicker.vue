<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import type { BuilderChoicesCatalog } from './builderTypes'

const props = defineProps<{
  catalog: BuilderChoicesCatalog
  draft: Record<string, unknown>
}>()

const emit = defineEmits<{
  select: [ref: string | undefined]
}>()

const { t } = useAppLocale()
const selectedRef = computed(() =>
  String(props.draft.background_feat_ref || '') || props.catalog.default_background_feat_ref || '',
)
const selectedName = computed(() =>
  props.catalog.origin_feats.find(opt => opt.ref === selectedRef.value)?.name
  || selectedRef.value,
)

function choose(ref: string) {
  emit('select', ref === props.catalog.default_background_feat_ref ? undefined : ref)
}
</script>

<template>
  <section
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2"
    data-testid="builder-background-feat"
  >
    <div class="flex items-center justify-between text-xs">
      <h4 class="font-semibold text-[var(--text-primary)]">{{ t('builderBackgroundFeat') }}</h4>
      <span class="text-[11px] text-[var(--text-muted)]">{{ selectedName }}</span>
    </div>
    <p class="text-[11px] text-[var(--text-muted)]">{{ t('builderBackgroundFeatHint') }}</p>
    <div class="flex flex-wrap gap-1.5">
      <button
        v-for="opt in catalog.origin_feats"
        :key="opt.ref"
        :data-testid="`background-feat-${opt.ref}`"
        type="button"
        class="px-2.5 py-1.5 rounded-lg border text-xs cursor-pointer"
        :class="selectedRef === opt.ref ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
        @click="choose(opt.ref)"
      >
        {{ opt.name }}
      </button>
    </div>
  </section>
</template>

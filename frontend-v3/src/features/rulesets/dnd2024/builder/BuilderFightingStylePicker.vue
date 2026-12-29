<script setup lang="ts">
import { computed } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { BuilderChoiceOption } from './builderTypes'

const props = defineProps<{
  options: BuilderChoiceOption[]
  selectedRef: string
}>()

const emit = defineEmits<{
  select: [ref: string | undefined]
}>()

const { t } = useAppLocale()

const selectedOption = computed(() =>
  props.options.find(opt => opt.ref === props.selectedRef) || null,
)

const staleSelectedRef = computed(() =>
  props.selectedRef && !selectedOption.value ? props.selectedRef : '',
)

function humanizeRef(ref: string): string {
  const slug = ref.split(':').at(-1) || ref
  const key = `dossierTerm_${slug}`
  const tr = t(key)
  return tr !== key ? tr : slug.replaceAll('_', ' ')
}

function toggle(ref: string) {
  emit('select', props.selectedRef === ref ? undefined : ref)
}
</script>

<template>
  <section
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2"
    data-testid="builder-fighting-style"
  >
    <div class="flex items-center justify-between gap-2 text-xs">
      <h4 class="font-semibold text-[var(--text-primary)]">{{ t('builderFightingStyleTitle') }}</h4>
      <span
        class="text-[11px]"
        :class="staleSelectedRef ? 'text-[var(--danger)] font-medium' : 'text-[var(--text-muted)]'"
      >
        {{ selectedOption?.name || (staleSelectedRef ? humanizeRef(staleSelectedRef) : t('builderFightingStyleUnselected')) }}
      </span>
    </div>
    <p class="text-[11px] text-[var(--text-muted)]">{{ t('builderFightingStyleHint') }}</p>
    <div class="flex flex-wrap gap-1.5">
      <DfButton
        v-if="staleSelectedRef"
        size="xs"
        variant="danger"
        aria-pressed="true"
        :data-testid="`fighting-style-${staleSelectedRef}`"
        data-stale="true"
        @click="toggle(staleSelectedRef)"
      >
        {{ humanizeRef(staleSelectedRef) }}
      </DfButton>
      <DfButton
        v-for="opt in options"
        :key="opt.ref"
        size="xs"
        :variant="selectedRef === opt.ref ? 'accent-soft' : 'outline'"
        :aria-pressed="selectedRef === opt.ref"
        :disabled="opt.available === false && selectedRef !== opt.ref"
        :data-testid="`fighting-style-${opt.ref}`"
        @click="toggle(opt.ref)"
      >
        {{ opt.name }}
      </DfButton>
    </div>
    <p
      v-if="selectedOption?.summary || selectedOption?.description"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/90 px-2.5 py-1.5 text-[11px] text-[var(--text-secondary)] leading-relaxed"
    >
      {{ selectedOption.summary || selectedOption.description }}
    </p>
  </section>
</template>

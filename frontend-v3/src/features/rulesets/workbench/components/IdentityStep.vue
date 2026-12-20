<script setup lang="ts">
import { computed } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import { toPlanOption, type BuilderChoices, type BuilderChoicesStatus } from '../choices'
import OptionPicker from './OptionPicker.vue'
import type { CharacterWorkbench } from '../workbenchTypes'
import type { PlanOption } from '../types.gen'

const props = withDefaults(defineProps<{
  workbench: CharacterWorkbench
  choices: BuilderChoices | null
  status?: BuilderChoicesStatus
  errorMessage?: string | null
}>(), {
  status: 'idle',
  errorMessage: null,
})

const emit = defineEmits<{
  retry: []
}>()

const { t } = useAppLocale()

type IdentityKey = 'species_ref' | 'class_ref' | 'background_ref'

interface IdentityGroup {
  key: IdentityKey
  label: string
  testid: string
  options: PlanOption[]
}

const loading = computed(() => (
  props.status === 'loading' || (props.choices === null && props.status !== 'error')
))

const groups = computed<IdentityGroup[]>(() => [
  {
    key: 'species_ref',
    label: t('workbenchWorkspace.species'),
    testid: 'identity-species',
    options: (props.choices?.species ?? []).map(toPlanOption),
  },
  {
    key: 'class_ref',
    label: t('workbenchWorkspace.class'),
    testid: 'identity-class',
    options: (props.choices?.classes ?? []).map(toPlanOption),
  },
  {
    key: 'background_ref',
    label: t('workbenchWorkspace.background'),
    testid: 'identity-background',
    options: (props.choices?.backgrounds ?? []).map(toPlanOption),
  },
])

function currentRefs(key: IdentityKey): string[] {
  const value = props.workbench.draft.value[key]
  return typeof value === 'string' && value ? [value] : []
}

function onSelect(key: IdentityKey, refs: string[]): void {
  const ref = refs[0] ?? ''
  if (!ref) return
  props.workbench.setDraftField(key, ref)
}
</script>

<template>
  <div data-testid="identity-step" class="space-y-3">
    <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('workbenchWorkspace.identityTitle') }}</h3>

    <div v-if="status === 'error'" class="space-y-1">
      <p data-testid="identity-error" class="text-xs text-[var(--danger)]">{{ errorMessage || t('workbenchWorkspace.choicesError') }}</p>
      <DfButton variant="ghost" size="xs" data-testid="identity-retry" @click="emit('retry')">{{ t('retry') }}</DfButton>
    </div>

    <p v-else-if="loading" data-testid="identity-loading" class="text-xs text-[var(--text-muted)]">
      {{ t('workbenchWorkspace.loadingChoices') }}
    </p>

    <div v-else class="space-y-3">
      <div v-for="group in groups" :key="group.key" :data-testid="group.testid" class="space-y-1">
        <p class="text-xs text-[var(--text-secondary)]">{{ group.label }}</p>
        <OptionPicker
          :options="group.options"
          :model-value="currentRefs(group.key)"
          :multiple="false"
          :allow-clear="false"
          @update:model-value="(refs) => onSelect(group.key, refs)"
        />
      </div>
    </div>
  </div>
</template>

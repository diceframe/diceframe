<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import { isRequirementExpanded } from '../uiState'
import IdentityStep from './IdentityStep.vue'
import RequirementBlock from './RequirementBlock.vue'
import type { BuilderChoices, BuilderChoicesStatus } from '../choices'
import type { CharacterWorkbench } from '../workbenchTypes'
import type { PlanOption } from '../types.gen'

const props = withDefaults(defineProps<{
  workbench: CharacterWorkbench
  choices?: BuilderChoices | null
  choicesStatus?: BuilderChoicesStatus
  choicesError?: string | null
  focusRequirementId?: string | null
}>(), {
  choices: null,
  choicesStatus: 'idle',
  choicesError: null,
  focusRequirementId: null,
})

const emit = defineEmits<{
  'retry-choices': []
  'inspect-option': [option: PlanOption]
}>()

const { t } = useAppLocale()
const root = ref<HTMLElement | null>(null)

const plan = computed(() => props.workbench.plan.value)
const requirements = computed(() => plan.value?.requirements ?? [])
const isCreation = computed(() => props.workbench.mode === 'creation')
const showEvaluating = computed(() => props.workbench.planStatus.value === 'loading' && !plan.value)
const showEmpty = computed(() => (
  !showEvaluating.value
  && requirements.value.length === 0
  && props.workbench.planStatus.value === 'fresh'
))

watch(
  () => props.focusRequirementId ?? null,
  async (id) => {
    if (!id) return
    const requirement = requirements.value.find((row) => row.id === id)
    if (!requirement) return
    if (!isRequirementExpanded(requirement, props.workbench.ui.value)) {
      props.workbench.toggleOverride(id, true)
    }
    await nextTick()
    const selector = `[data-requirement-id="${id.replace(/["\\]/g, '\\$&')}"]`
    const target = root.value?.querySelector<HTMLElement>(selector)
    target?.focus()
  },
)
</script>

<template>
  <div ref="root" data-testid="workbench-workspace" class="space-y-4">
    <IdentityStep
      v-if="isCreation"
      :workbench="workbench"
      :choices="choices"
      :status="choicesStatus"
      :error-message="choicesError"
      @retry="emit('retry-choices')"
    />

    <p v-if="!isCreation" data-testid="advancement-readonly" class="text-xs text-[var(--text-muted)]">
      {{ t('workbenchWorkspace.advancementReadOnly') }}
    </p>

    <p v-if="showEvaluating" data-testid="workspace-evaluating" class="text-xs text-[var(--text-muted)]">
      {{ t('workbenchWorkspace.evaluating') }}
    </p>
    <p v-else-if="showEmpty" data-testid="workspace-empty" class="text-xs text-[var(--text-muted)]">
      {{ t('workbenchWorkspace.noRequirements') }}
    </p>
    <div v-else class="space-y-3">
      <RequirementBlock
        v-for="requirement in requirements"
        :key="requirement.id"
        :workbench="workbench"
        :requirement="requirement"
        :data-requirement-id="requirement.id"
        @inspect-option="(option) => emit('inspect-option', option)"
      />
    </div>
  </div>
</template>

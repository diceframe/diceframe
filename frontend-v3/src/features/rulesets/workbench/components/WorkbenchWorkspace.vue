<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import { isRequirementExpanded } from '../uiState'
import { formatWorkbenchIssue } from '../errors'
import AdvancementRequirementBlock from './AdvancementRequirementBlock.vue'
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
const isAdvancement = computed(() => props.workbench.mode === 'advancement')
const globalIssues = computed(() => props.workbench.issues.value.filter(
  (issue) => !issue.requirement_id && (issue.severity ?? 'error') !== 'info',
))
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

    <section v-if="isAdvancement && globalIssues.length > 0" data-testid="advancement-issues" class="space-y-1 rounded-xl border border-[var(--accent-border)] p-2">
      <h3 class="text-xs font-medium text-[var(--accent-strong)]">{{ t('workbenchAdvancement.issuesTitle') }}</h3>
      <ul class="space-y-0.5">
        <li v-for="(issue, index) in globalIssues" :key="index" class="text-xs text-[var(--text-secondary)]">
          {{ formatWorkbenchIssue(t, issue) }}
        </li>
      </ul>
    </section>

    <p v-if="showEvaluating" data-testid="workspace-evaluating" class="text-xs text-[var(--text-muted)]">
      {{ t('workbenchWorkspace.evaluating') }}
    </p>
    <p v-else-if="showEmpty" data-testid="workspace-empty" class="text-xs text-[var(--text-muted)]">
      {{ t('workbenchWorkspace.noRequirements') }}
    </p>
    <div v-else class="space-y-3">
      <template v-if="isAdvancement">
        <AdvancementRequirementBlock
          v-for="requirement in requirements"
          :key="requirement.id"
          :workbench="workbench"
          :requirement="requirement"
          :data-requirement-id="requirement.id"
          @inspect-option="(option) => emit('inspect-option', option)"
        />
      </template>
      <template v-else>
        <RequirementBlock
          v-for="requirement in requirements"
          :key="requirement.id"
          :workbench="workbench"
          :requirement="requirement"
          :data-requirement-id="requirement.id"
          @inspect-option="(option) => emit('inspect-option', option)"
        />
      </template>
    </div>
  </div>
</template>

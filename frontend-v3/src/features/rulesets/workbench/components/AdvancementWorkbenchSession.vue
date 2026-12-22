<script setup lang="ts">
import { computed } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import { browserStorage } from '../storage'
import { useCharacterWorkbench } from '../workbench'
import WorkbenchLayout from './WorkbenchLayout.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { WorkbenchApi } from '../api'
import type { ContentLocale } from '../draft'
import type { WorkbenchTarget } from '../types.gen'

const props = withDefaults(defineProps<{
  ruleId: string
  contentLocale: ContentLocale
  target: WorkbenchTarget
  targetLevel: number
  api?: WorkbenchApi
}>(), {
  api: undefined,
})

const emit = defineEmits<{
  applied: [character: JsonRecord]
}>()

const { t } = useAppLocale()

const wb = useCharacterWorkbench({
  ruleId: props.ruleId,
  mode: 'advancement',
  contentLocale: props.contentLocale,
  target: props.target,
  targetLevel: props.targetLevel,
  storage: null,
  seenStorage: browserStorage(),
  migrateLegacy: false,
  debounceMs: 120,
  api: props.api,
})

const committing = computed(() => wb.commitStatus.value === 'committing')
const canCommit = computed(() => (
  wb.planStatus.value === 'fresh'
  && wb.evaluationStatus.value === 'fresh'
  && wb.readiness.value === 'ready'
  && !wb.requiresReload.value
  && !committing.value
))

async function commit(): Promise<void> {
  const result = await wb.commit()
  if (!result) return
  emit('applied', result.character as JsonRecord)
}
</script>

<template>
  <div data-testid="advancement-workbench-session">
    <WorkbenchLayout :workbench="wb">
      <template #actions>
        <DfButton
          size="xs"
          variant="primary"
          data-testid="advancement-commit"
          :disabled="!canCommit"
          :loading="committing"
          @click="commit"
        >
          {{ t('rulesetAdvApply') }}
        </DfButton>
      </template>
    </WorkbenchLayout>
  </div>
</template>

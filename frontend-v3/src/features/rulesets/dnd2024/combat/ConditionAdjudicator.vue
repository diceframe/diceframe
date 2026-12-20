<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Scale } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

export interface AdjudicableCondition {
  id: string
  name: string
  summary: string
}

export interface AdjudicationTarget {
  id: string
  name: string
}

const props = defineProps<{
  conditions: AdjudicableCondition[]
  targets: AdjudicationTarget[]
  busy?: boolean
}>()

const emit = defineEmits<{
  submit: [payload: { target_id: string; condition: string; action: 'apply' | 'remove' }]
}>()

const { t } = useAppLocale()
const targetId = ref('')
const conditionId = ref('')

watch(
  () => props.targets,
  list => {
    if (!list.some(item => item.id === targetId.value)) targetId.value = list[0]?.id ?? ''
  },
  { immediate: true },
)
watch(
  () => props.conditions,
  list => {
    if (!list.some(item => item.id === conditionId.value)) conditionId.value = list[0]?.id ?? ''
  },
  { immediate: true },
)

const selected = computed(() => props.conditions.find(item => item.id === conditionId.value))
const ready = computed(() => Boolean(targetId.value && conditionId.value) && !props.busy)

function send(action: 'apply' | 'remove'): void {
  if (!ready.value) return
  emit('submit', { target_id: targetId.value, condition: conditionId.value, action })
}
</script>

<template>
  <section
    v-if="conditions.length"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-2.5"
    data-testid="gm-condition-adjudicator"
  >
    <div class="flex items-center gap-1.5 text-xs font-semibold text-[var(--accent-strong)]">
      <Scale class="h-3.5 w-3.5" />
      <span>{{ t('combatConditionAdjTitle') }}</span>
    </div>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <label class="block text-xs text-[var(--text-muted)] space-y-1">
        <span>{{ t('combatConditionAdjTarget') }}</span>
        <select
          v-model="targetId"
          :disabled="busy"
          class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)]"
        >
          <option v-for="target in targets" :key="target.id" :value="target.id">
            {{ target.name }}
          </option>
        </select>
      </label>
      <label class="block text-xs text-[var(--text-muted)] space-y-1">
        <span>{{ t('combatConditionAdjPick') }}</span>
        <select
          v-model="conditionId"
          :disabled="busy"
          class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)]"
        >
          <option v-for="condition in conditions" :key="condition.id" :value="condition.id">
            {{ condition.name }}
          </option>
        </select>
      </label>
    </div>
    <p
      v-if="selected"
      class="rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] px-2.5 py-2 text-xs text-[var(--text-secondary)] leading-relaxed"
      data-testid="gm-condition-summary"
    >
      {{ selected.summary }}
    </p>
    <p class="text-[11px] text-[var(--text-muted)]">{{ t('combatConditionAdjHint') }}</p>
    <div class="flex flex-wrap gap-2">
      <DfButton size="xs" variant="primary" :disabled="!ready" :loading="busy" @click="send('apply')">
        {{ t('combatConditionAdjApply') }}
      </DfButton>
      <DfButton size="xs" variant="outline" :disabled="!ready" :loading="busy" @click="send('remove')">
        {{ t('combatConditionAdjRemove') }}
      </DfButton>
    </div>
  </section>
</template>

<style scoped>
</style>

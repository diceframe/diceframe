<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import LegendaryActionForm from './LegendaryActionForm.vue'
import { formatLegendaryBlockedReason } from './combatSupport'
import {
  legendaryGroups,
  legendaryOptionKey,
  legendarySkipRow,
} from './legendaryActionSupport'
import type { BattleToken } from './battleView'
import type { GridCombat, PlaceableArea } from './useGridCombat'
import type {
  RulesetCombatAction,
  RulesetLegendaryActionRow,
} from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  actions: RulesetCombatAction[]
  tokens?: BattleToken[]
  grid: GridCombat
  isGm?: boolean
  busy?: boolean
}>(), {
  tokens: () => [],
  isGm: false,
  busy: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
  'placeable-change': [value: PlaceableArea | null]
}>()

const { t } = useAppLocale()
const groups = computed(() => legendaryGroups(props.actions))
const skipRow = computed(() => legendarySkipRow(props.actions))
const windowId = computed(() => (
  skipRow.value?.window_id || groups.value[0]?.options[0]?.window_id || ''
))

const selectedKey = ref('')
const selectedOption = computed<RulesetLegendaryActionRow | null>(() => {
  const [actorId, optionId] = selectedKey.value.split('::')
  if (!actorId || !optionId) return null
  const group = groups.value.find(item => item.actorId === actorId)
  return group?.options.find(item => item.option_id === optionId) || null
})

function isSelected(actorId: string, option: RulesetLegendaryActionRow): boolean {
  return selectedKey.value === legendaryOptionKey(actorId, option.option_id)
}

function selectOption(option: RulesetLegendaryActionRow): void {
  if (!option.available || props.busy) return
  selectedKey.value = legendaryOptionKey(String(option.actor_id || ''), option.option_id)
}

function blockedText(option: RulesetLegendaryActionRow): string {
  return formatLegendaryBlockedReason(option.blocked_reason, t)
}

function submitSkip(): void {
  if (!windowId.value || props.busy) return
  emit('submit', { type: 'legendary_action.skip', window_id: windowId.value })
}

// A refresh can remove the chosen option or mark it blocked: close the form.
watch(selectedOption, (row) => {
  if (selectedKey.value && (!row || !row.available)) selectedKey.value = ''
})

// The active form re-announces its own placement right after mounting; close
// the previous placement first so a stale area can never outlive its option.
watch(selectedKey, () => {
  props.grid.clearPlacement()
  emit('placeable-change', null)
})

onBeforeUnmount(() => {
  props.grid.clearPlacement()
  emit('placeable-change', null)
})
</script>

<template>
  <div
    v-if="isGm && (groups.length || skipRow)"
    class="rounded-xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl p-3 space-y-2.5"
    data-testid="legendary-action-window"
  >
    <div class="flex items-center justify-between gap-2">
      <div class="inline-flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
        <Sparkles class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>{{ t('combatLegendaryWindowTitle') }}</span>
      </div>
      <DfButton
        size="xs"
        variant="outline"
        :disabled="busy || !windowId"
        data-testid="legendary-skip"
        @click="submitSkip"
      >
        {{ t('combatLegendarySkip') }}
      </DfButton>
    </div>

    <div
      v-for="group in groups"
      :key="group.actorId"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-2"
      data-testid="legendary-group"
      :data-actor-id="group.actorId"
    >
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
        <strong class="text-[var(--text-primary)]">{{ group.actorName }}</strong>
        <span class="text-[var(--text-muted)]" data-testid="legendary-uses-left">
          {{ t('combatLegendaryUsesLeft', { count: group.usesLeft }) }}
        </span>
      </div>

      <div class="space-y-1.5">
        <div v-for="option in group.options" :key="option.option_id" class="space-y-1.5">
          <div class="flex flex-wrap items-center gap-2">
            <DfButton
              size="xs"
              :variant="isSelected(group.actorId, option) ? 'primary' : 'outline'"
              :disabled="!option.available || busy"
              data-testid="legendary-option"
              :data-option-id="option.option_id"
              @click="selectOption(option)"
            >
              {{ option.label || option.option_id }}
            </DfButton>
            <span class="text-[11px] text-[var(--text-muted)]">
              {{ t('combatLegendaryCost', { cost: Number(option.cost ?? 1) }) }}
            </span>
            <span
              v-if="!option.available"
              class="text-[11px] text-[var(--warning)]"
              data-testid="legendary-blocked"
              :data-option-id="option.option_id"
            >
              {{ blockedText(option) }}
            </span>
          </div>

          <LegendaryActionForm
            v-if="isSelected(group.actorId, option)"
            :key="selectedKey"
            :option="option"
            :tokens="tokens"
            :grid="grid"
            :busy="busy"
            @submit="emit('submit', $event)"
            @placeable-change="emit('placeable-change', $event)"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
</style>

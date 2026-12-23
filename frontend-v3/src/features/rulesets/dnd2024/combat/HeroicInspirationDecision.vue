<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetCombatActor, RulesetPendingDecision } from './types'

const props = withDefaults(defineProps<{
  decision: RulesetPendingDecision
  actors?: RulesetCombatActor[]
  busy?: boolean
}>(), {
  actors: () => [],
  busy: false,
})

const emit = defineEmits<{
  decide: [option: string, extra?: JsonRecord]
}>()

const { t } = useAppLocale()
const isHeroicReroll = computed(() => props.decision.kind === 'heroic_inspiration_reroll')
const isHeroicTransfer = computed(() => props.decision.kind === 'heroic_inspiration_transfer')
const heroicRolls = computed<number[]>(() => (
  Array.isArray(props.decision.rolls) ? (props.decision.rolls as unknown[]).map(Number) : []
))
const heroicSides = computed<number[]>(() => (
  Array.isArray(props.decision.die_sides) ? (props.decision.die_sides as unknown[]).map(Number) : []
))
const heroicSelectable = computed<number[]>(() => {
  const raw = props.decision.selectable_indexes
  if (Array.isArray(raw)) return raw.map(Number)
  return heroicRolls.value.map((_, idx) => idx)
})

const selectedDieIndex = ref(0)
watch(() => props.decision.decision_id, () => {
  selectedDieIndex.value = heroicSelectable.value[0] ?? 0
}, { immediate: true })

const transferTargets = computed<Array<{ uid: string; label: string }>>(() => {
  const ids = Array.isArray(props.decision.eligible_target_ids)
    ? (props.decision.eligible_target_ids as unknown[]).map(String)
    : []
  return ids.map(uid => {
    const actor = props.actors.find(a => a.actor_id === `player:${uid}` || a.actor_id === uid)
    return { uid, label: actor?.name || uid }
  })
})
</script>

<template>
  <template v-if="isHeroicReroll">
    <p class="text-xs text-[var(--text-secondary)]">{{ t('combatDecisionHeroicRerollPick') }}</p>
    <div class="flex flex-wrap gap-2" role="group" :aria-label="t('combatDecisionHeroicRerollPick')">
      <button
        v-for="idx in heroicSelectable"
        :key="idx"
        type="button"
        class="rounded-lg border px-2.5 py-1.5 text-xs font-mono font-semibold cursor-pointer"
        :class="selectedDieIndex === idx
          ? 'border-[var(--accent-border)] bg-[var(--bg-surface-1)] text-[var(--accent-strong)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 text-[var(--text-primary)]'"
        :aria-pressed="selectedDieIndex === idx"
        :data-testid="`heroic-reroll-die-${idx}`"
        @click="selectedDieIndex = idx"
      >
        <span>{{ heroicRolls[idx] }}</span>
        <span v-if="heroicSides[idx]" class="ml-1 text-[10px] text-[var(--text-muted)]">d{{ heroicSides[idx] }}</span>
      </button>
    </div>
    <div class="flex flex-wrap gap-2">
      <DfButton
        size="xs"
        variant="primary"
        :loading="busy"
        data-testid="heroic-reroll-spend"
        @click="emit('decide', 'spend', { die_index: selectedDieIndex })"
      >
        {{ t('combatDecisionHeroicRerollSpend') }}
      </DfButton>
      <DfButton
        size="xs"
        variant="outline"
        :loading="busy"
        data-testid="heroic-reroll-keep"
        @click="emit('decide', 'decline')"
      >
        {{ t('combatDecisionHeroicRerollKeep') }}
      </DfButton>
    </div>
  </template>

  <template v-else-if="isHeroicTransfer">
    <p class="text-xs text-[var(--text-secondary)]">{{ t('combatDecisionHeroicTransferHint') }}</p>
    <div class="flex flex-wrap gap-2">
      <DfButton
        v-for="target in transferTargets"
        :key="target.uid"
        size="xs"
        variant="primary"
        :loading="busy"
        :data-testid="`heroic-transfer-target-${target.uid}`"
        @click="emit('decide', target.uid)"
      >
        {{ t('combatDecisionHeroicTransferTarget', { name: target.label }) }}
      </DfButton>
      <DfButton
        size="xs"
        variant="outline"
        :loading="busy"
        data-testid="heroic-transfer-decline"
        @click="emit('decide', 'decline')"
      >
        {{ t('combatDecisionHeroicTransferDecline') }}
      </DfButton>
    </div>
  </template>
</template>

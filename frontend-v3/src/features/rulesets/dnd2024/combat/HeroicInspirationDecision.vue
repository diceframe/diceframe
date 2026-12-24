<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetCombatActor, RulesetPendingDecision } from '@/features/rulesets/contracts/playContract'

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
const rerollWindowCode = computed(() => (
  props.decision.kind === 'check_window' ? String(props.decision.window_code || '') : ''
))
const isHeroicReroll = computed(() => rerollWindowCode.value === 'heroic_inspiration')
const isLuckReroll = computed(() => rerollWindowCode.value === 'halfling_luck')
const isReroll = computed(() => isHeroicReroll.value || isLuckReroll.value)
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
  <template v-if="isReroll">
    <p class="text-xs text-[var(--text-secondary)]">{{ isLuckReroll ? t('combatDecisionLuckRerollPick') : t('combatDecisionHeroicRerollPick') }}</p>
    <div class="flex flex-wrap gap-2" role="group" :aria-label="isLuckReroll ? t('combatDecisionLuckRerollPick') : t('combatDecisionHeroicRerollPick')">
      <DfButton
        v-for="idx in heroicSelectable"
        :key="idx"
        size="xs"
        :variant="selectedDieIndex === idx ? 'accent-soft' : 'outline'"
        class="font-mono"
        :aria-pressed="selectedDieIndex === idx"
        :data-testid="`heroic-reroll-die-${idx}`"
        @click="selectedDieIndex = idx"
      >
        <span>{{ heroicRolls[idx] }}</span>
        <span v-if="heroicSides[idx]" class="text-[10px] opacity-70">d{{ heroicSides[idx] }}</span>
      </DfButton>
    </div>
    <div class="flex flex-wrap gap-2">
      <DfButton
        size="xs"
        variant="primary"
        :loading="busy"
        :data-testid="isLuckReroll ? 'luck-reroll-spend' : 'heroic-reroll-spend'"
        @click="emit('decide', 'spend', { die_index: selectedDieIndex })"
      >
        {{ isLuckReroll ? t('combatDecisionLuckRerollSpend') : t('combatDecisionHeroicRerollSpend') }}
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

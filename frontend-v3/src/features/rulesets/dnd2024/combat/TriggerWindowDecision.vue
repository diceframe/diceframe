<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { localizeCombatTerm } from './combatSupport'
import type {
  RulesetCombatActor,
  RulesetPendingDecision,
  RulesetTriggerOffer,
} from '@/features/rulesets/contracts/playContract'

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
const localizedTerm = (val: unknown) => localizeCombatTerm(val, t)
const targetName = (actorId: string) => (
  props.actors.find(a => a.actor_id === actorId)?.name || actorId || t('combatNone')
)

const triggerOffers = computed<RulesetTriggerOffer[]>(() => (
  props.decision.kind === 'trigger_window' && Array.isArray(props.decision.offers)
    ? props.decision.offers
    : []
))
const triggerSlots = ref<Record<string, number>>({})
const triggerSourceId = computed(() => {
  const summary = props.decision.trigger_summary
  return String(
    props.decision.source_actor_id
    || (summary && typeof summary === 'object' ? (summary as JsonRecord).source_actor_id : '')
    || '',
  )
})

watch(triggerOffers, rows => {
  const next: Record<string, number> = {}
  for (const offer of rows) {
    const options = offer.slot_options || []
    if (!options.length) continue
    const first = Number(options[0].slot_level ?? 0)
    const prev = triggerSlots.value[offer.offer_id]
    next[offer.offer_id] = options.some(opt => Number(opt.slot_level) === prev) ? prev : first
  }
  triggerSlots.value = next
}, { immediate: true })

function triggerOfferLabel(offer: RulesetTriggerOffer): string {
  return String(offer.name || localizedTerm(offer.source_ref || offer.offer_id))
}

function triggerOfferSlot(offer: RulesetTriggerOffer): number {
  return Number(triggerSlots.value[offer.offer_id] ?? offer.slot_options?.[0]?.slot_level ?? 0)
}

function selectTriggerSlot(offer: RulesetTriggerOffer, value: string | number): void {
  triggerSlots.value = { ...triggerSlots.value, [offer.offer_id]: Number(value) }
}

function triggerOfferPreview(offer: RulesetTriggerOffer): string {
  const preview = offer.preview
  if (!preview || typeof preview !== 'object') return ''
  const parts: string[] = []
  const dice = preview.dice ?? preview.damage
  if (dice) parts.push(String(dice))
  if (preview.damage_type) parts.push(localizedTerm(preview.damage_type))
  return parts.join(' · ')
}

function chooseTriggerOffer(offer: RulesetTriggerOffer): void {
  const extra: JsonRecord = { offer_id: offer.offer_id }
  if (offer.kind === 'spell' && (offer.slot_options || []).length) {
    extra.slot_level = triggerOfferSlot(offer)
  }
  emit('decide', 'use', extra)
}
</script>

<template>
  <div class="space-y-2.5">
    <p class="text-xs text-[var(--text-secondary)]">
      {{ t('combatDecisionTriggerHint', { source: targetName(triggerSourceId) }) }}
    </p>
    <div class="space-y-2">
      <div
        v-for="offer in triggerOffers"
        :key="offer.offer_id"
        class="flex flex-wrap items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 text-xs"
        :data-offer-id="offer.offer_id"
      >
        <strong class="text-[var(--text-primary)]">{{ triggerOfferLabel(offer) }}</strong>
        <span class="rounded-full border border-[var(--accent-border)] px-2 py-0.5 text-[10px] text-[var(--accent-strong)]">
          {{ t('combatDecisionTriggerReactionCost') }}
        </span>
        <span v-if="triggerOfferPreview(offer)" class="text-[var(--text-secondary)]">
          {{ triggerOfferPreview(offer) }}
        </span>
        <DfSelect
          v-if="offer.kind === 'spell' && (offer.slot_options || []).length > 1"
          size="xs"
          class="rounded-md font-mono"
          :aria-label="t('combatSpellSlotLabel')"
          :model-value="triggerOfferSlot(offer)"
          @update:model-value="selectTriggerSlot(offer, $event)"
        >
          <option v-for="slot in offer.slot_options" :key="Number(slot.slot_level)" :value="Number(slot.slot_level)">
            {{ Number(slot.slot_level) === 0 ? t('combatDecisionSlotFree') : `Lv.${slot.slot_level}` }}
          </option>
        </DfSelect>
        <DfButton
          size="xs"
          variant="primary"
          :loading="busy"
          :data-testid="`trigger-offer-use-${offer.offer_id}`"
          @click="chooseTriggerOffer(offer)"
        >
          {{ t('combatDecisionTriggerUse') }}
        </DfButton>
      </div>
    </div>
    <div class="flex flex-wrap gap-2">
      <DfButton data-testid="trigger-window-decline" size="xs" variant="outline" :loading="busy" @click="emit('decide', 'decline')">
        {{ t('combatDecisionDecline') }}
      </DfButton>
    </div>
  </div>
</template>

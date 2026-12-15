<script setup lang="ts">
import { computed, withDefaults } from 'vue'
import { NIcon } from 'naive-ui'
import { BookOutline, ChatbubbleEllipsesOutline, DiceOutline, ShieldOutline, SparklesOutline } from '@vicons/ionicons5'
import type { GameDetail, RulesetCombatAction } from '@/api/types'
import CombatActionsTool from '@/components/play/CombatActionsTool.vue'
import { useLocale } from '@/composables/useLocale'
import SequentialActionComposer from '@/features/play/SequentialActionComposer.vue'

const props = withDefaults(defineProps<{
  visible: boolean
  menuLabel: string
  canFreeRoll: boolean
  freeRollLabel: string
  canAskKp: boolean
  detail: GameDetail
  gameKey: string
  selfUid: string
  actorId: string
  isGm: boolean
  hasSequentialActionCapability: boolean
  availableActions: RulesetCombatAction[]
  hasCampaignGuidance: boolean
  campaignLabel: string
  hasAuthoritativeCombat: boolean
  combatLabel: string
  hasFieldActions?: boolean
  fieldLabel?: string
}>(), {
  hasFieldActions: false,
  fieldLabel: '',
})

defineEmits<{
  'open-free-roll': []
  'open-kp-question': []
  'refresh-game': []
  'refresh-ruleset': []
  'open-ruleset-tool': [tool: 'campaign' | 'combat' | 'field']
}>()

const { t } = useLocale()
const gmTitle = computed(() => (props.detail?.gm_title || '').trim() || 'GM')
</script>

<template>
  <div v-if="visible" class="ruleset-context-tools" :aria-label="menuLabel">
    <button
      v-if="canFreeRoll"
      class="free-roll-tool-trigger"
      data-testid="free-roll-trigger"
      type="button"
      :title="freeRollLabel"
      :aria-label="freeRollLabel"
      @click="$emit('open-free-roll')"
    ><NIcon :component="DiceOutline" /><span>{{ freeRollLabel }}</span></button>
    <button
      v-if="canAskKp"
      class="kp-question-tool-trigger"
      type="button"
      :title="t('kpQuestionHint')"
      :aria-label="t('kpQuestionAction', { gm: gmTitle })"
      @click="$emit('open-kp-question')"
    ><NIcon :component="ChatbubbleEllipsesOutline" /><span>{{ t('kpQuestionAction', { gm: gmTitle }) }}</span></button>
    <CombatActionsTool
      :detail="detail"
      :game-key="gameKey"
      :self-uid="selfUid"
      :is-gm="isGm"
      @changed="$emit('refresh-game')"
    />
    <SequentialActionComposer
      v-if="hasSequentialActionCapability"
      :game-key="gameKey"
      :actor-id="actorId"
      :actions="availableActions"
      :sequential-checks="Boolean(detail?.ruleset_runtime?.capabilities?.sequential_checks)"
      :composite-action="Boolean(detail?.ruleset_runtime?.capabilities?.composite_action)"
      @changed="$emit('refresh-ruleset')"
    />
    <button
      v-if="hasCampaignGuidance"
      class="campaign-tool-trigger"
      data-testid="dnd5e-campaign-tool"
      type="button"
      :title="campaignLabel"
      :aria-label="campaignLabel"
      @click="$emit('open-ruleset-tool', 'campaign')"
    ><NIcon :component="BookOutline" /><span>{{ campaignLabel }}</span></button>
    <button
      v-if="hasAuthoritativeCombat"
      class="combat-tool-trigger"
      data-testid="dnd5e-combat-tool"
      type="button"
      :title="combatLabel"
      :aria-label="combatLabel"
      @click="$emit('open-ruleset-tool', 'combat')"
    ><NIcon :component="ShieldOutline" /><span>{{ combatLabel }}</span></button>
    <button
      v-if="hasFieldActions"
      class="field-tool-trigger"
      data-testid="dnd5e-field-tool"
      type="button"
      :title="fieldLabel"
      :aria-label="fieldLabel"
      @click="$emit('open-ruleset-tool', 'field')"
    ><NIcon :component="SparklesOutline" /><span>{{ fieldLabel }}</span></button>
  </div>
</template>

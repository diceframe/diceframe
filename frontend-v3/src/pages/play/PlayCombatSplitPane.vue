<script setup lang="ts">
import { computed } from 'vue'
import type { GameplayResponse, JsonRecord } from '@/api/modules/rulesetGameplay'
import DfButton from '@/components/ui/DfButton.vue'
import type { RulesetPendingDecision } from '@/features/rulesets/contracts/playContract'
import { resolveRulesetUi } from '@/features/rulesets/uiRegistry'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  gameKey: string
  runId?: string
  graphProjection?: Record<string, unknown> | null
  focusedNodeId?: string
  ruleId?: string
  rulesetId?: string
  actorId: string
  isGm: boolean
  gameplayRes: GameplayResponse | null
  busy: boolean
  fullscreen?: boolean
}>(), {
  ruleId: '',
  rulesetId: '',
  fullscreen: false,
})

const emit = defineEmits<{
  close: []
  'toggle-fullscreen': []
  submit: [payload: JsonRecord]
  decide: [decision: RulesetPendingDecision, option: string, extra?: JsonRecord]
}>()

const { t } = useAppLocale()
const combatStage = computed(() => resolveRulesetUi(props.rulesetId, props.ruleId)?.combatStage || null)
const onDecide = (dec: RulesetPendingDecision, opt: string, extra?: JsonRecord) => emit('decide', dec, opt, extra)
</script>

<template>
  <template v-if="combatStage">
    <component
      :is="combatStage"
      v-if="fullscreen"
      :game-key="gameKey"
      :run-id="runId || ''"
      :graph-projection="graphProjection || null"
      :focused-node-id="focusedNodeId || ''"
      :rule-id="ruleId"
      :actor-id="actorId"
      :is-gm="isGm"
      :gameplay-res="gameplayRes"
      :busy="busy"
      fullscreen
      can-fullscreen
      show-close
      @toggle-fullscreen="emit('toggle-fullscreen')"
      @close="emit('close')"
      @submit="emit('submit', $event)"
      @decide="onDecide"
    />
    <div
      v-else
      class="hidden lg:flex lg:flex-col flex-1 min-w-0 min-h-0 overflow-y-auto p-3 border-r border-[var(--border-subtle)] bg-[var(--bg-canvas)]/45"
      data-testid="play-combat-split"
    >
      <component
        :is="combatStage"
        :game-key="gameKey"
        :run-id="runId || ''"
        :graph-projection="graphProjection || null"
        :focused-node-id="focusedNodeId || ''"
        :rule-id="ruleId"
        :actor-id="actorId"
        :is-gm="isGm"
        :gameplay-res="gameplayRes"
        :busy="busy"
        split-layout
        can-fullscreen
        show-close
        @toggle-fullscreen="emit('toggle-fullscreen')"
        @close="emit('close')"
        @submit="emit('submit', $event)"
        @decide="onDecide"
      />
    </div>
  </template>
  <div
    v-else
    class="flex flex-col items-center justify-center gap-2 p-4 border-r border-[var(--border-subtle)] bg-[var(--bg-canvas)]/45 min-w-0 min-h-0"
    data-testid="play-combat-split"
  >
    <DfButton variant="outline" size="sm" @click="emit('close')">{{ t('close') }}</DfButton>
  </div>
</template>

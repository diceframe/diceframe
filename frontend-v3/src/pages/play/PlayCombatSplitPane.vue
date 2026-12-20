<script setup lang="ts">
import type { GameplayResponse, JsonRecord } from '@/api/modules/rulesetGameplay'
import Dnd2024CombatStage from '@/features/rulesets/dnd2024/combat/Dnd2024CombatStage.vue'
import type { RulesetPendingDecision } from '@/features/rulesets/dnd2024/combat/types'

withDefaults(defineProps<{
  gameKey: string
  ruleId?: string
  actorId: string
  isGm: boolean
  gameplayRes: GameplayResponse | null
  busy: boolean
  fullscreen?: boolean
}>(), {
  ruleId: '',
  fullscreen: false,
})

const emit = defineEmits<{
  close: []
  'toggle-fullscreen': []
  submit: [payload: JsonRecord]
  decide: [decision: RulesetPendingDecision, option: string, extra?: JsonRecord]
}>()
</script>

<template>
  <Dnd2024CombatStage
    v-if="fullscreen"
    :game-key="gameKey"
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
    @decide="(dec, opt, extra) => emit('decide', dec, opt, extra)"
  />
  <div
    v-else
    class="hidden lg:flex lg:flex-col flex-1 min-w-0 min-h-0 overflow-y-auto p-3 border-r border-[var(--border-subtle)] bg-[var(--bg-canvas)]/45"
    data-testid="play-combat-split"
  >
    <Dnd2024CombatStage
      :game-key="gameKey"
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
      @decide="(dec, opt, extra) => emit('decide', dec, opt, extra)"
    />
  </div>
</template>

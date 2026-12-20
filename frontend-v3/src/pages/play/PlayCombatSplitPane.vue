<script setup lang="ts">
import { X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { GameplayResponse, JsonRecord } from '@/api/modules/rulesetGameplay'
import Dnd2024CombatStage from '@/features/rulesets/dnd2024/combat/Dnd2024CombatStage.vue'
import type { RulesetPendingDecision } from '@/features/rulesets/dnd2024/combat/types'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  gameKey: string
  actorId: string
  isGm: boolean
  gameplayRes: GameplayResponse | null
  busy: boolean
}>()

const emit = defineEmits<{
  close: []
  submit: [payload: JsonRecord]
  decide: [decision: RulesetPendingDecision, option: string, extra?: JsonRecord]
}>()

const { t } = useAppLocale()
</script>

<template>
  <div
    class="hidden lg:flex lg:flex-col flex-1 min-w-0 min-h-0 overflow-y-auto p-3 border-r border-[var(--border-subtle)] bg-[var(--bg-canvas)]/45"
    data-testid="play-combat-split"
  >
    <div class="flex items-center justify-between gap-2 pb-2 mb-2 border-b border-[var(--border-subtle)]">
      <strong class="text-xs font-semibold text-[var(--accent-strong)]">{{ t('rulesetTabCombat') }}</strong>
      <DfButton size="xs" variant="ghost" @click="emit('close')">
        <X class="h-3.5 w-3.5" />
        <span>{{ t('combatExitSplit') }}</span>
      </DfButton>
    </div>
    <Dnd2024CombatStage
      :game-key="gameKey"
      :actor-id="actorId"
      :is-gm="isGm"
      :gameplay-res="gameplayRes"
      :busy="busy"
      split-layout
      @submit="emit('submit', $event)"
      @decide="(dec, opt, extra) => emit('decide', dec, opt, extra)"
    />
  </div>
</template>

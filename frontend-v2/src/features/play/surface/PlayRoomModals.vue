<script setup lang="ts">
import type { CharacterCard, WorldCandidate } from '@/api/types'
import Modal from '@/components/ui/Modal.vue'
import { useLocale } from '@/composables/useLocale'
import { characterCardRuleName } from '@/utils/characterCards'

defineProps<{
  showCards: boolean
  cards: CharacterCard[]
  adoptLocked: boolean
  showWorldSwitch: boolean
  currentWorldId: string
  worldCandidates: WorldCandidate[]
  showGameSettings: boolean
  isGm: boolean
  rewardPolicyMode: string
  rewardPolicyCap: string
  economyEditableUnitSuffix: string
  awayPolicyInput: 'pause' | 'ai_takeover'
}>()

const emit = defineEmits<{
  'close-cards': []
  'select-card': [card: CharacterCard]
  'close-world-switch': []
  'switch-world': [worldId: string]
  'close-game-settings': []
  'update:rewardPolicyMode': [value: string]
  'update:rewardPolicyCap': [value: string]
  'update:awayPolicyInput': [value: 'pause' | 'ai_takeover']
  'touch-reward-policy': []
  'touch-away-policy': []
  'save-game-settings': []
}>()

const { t } = useLocale()

function onRewardModeChange(event: Event) {
  emit('update:rewardPolicyMode', (event.target as HTMLSelectElement).value)
  emit('touch-reward-policy')
}

function onRewardCapInput(event: Event) {
  emit('update:rewardPolicyCap', (event.target as HTMLInputElement).value)
  emit('touch-reward-policy')
}

function onAwayPolicyChange(event: Event) {
  const value = (event.target as HTMLSelectElement).value === 'ai_takeover' ? 'ai_takeover' : 'pause'
  emit('update:awayPolicyInput', value)
  emit('touch-away-policy')
}
</script>

<template>
  <div v-if="showCards" class="modal" @click.self="emit('close-cards')">
    <section class="dialog">
      <header><h2>{{ t('sharedCharacterLibrary') }}</h2><button @click="emit('close-cards')">×</button></header>
      <p v-if="adoptLocked" class="muted adopt-locked-hint">{{ t('adoptRequiresGmHint') }}</p>
      <p v-else>{{ t('replaceCharacterHint') }}</p>
      <button v-for="c in cards" :key="c.card_id || c.id || c.character_name" class="card-choice" :disabled="adoptLocked" @click="emit('select-card', c)">
        <strong>{{ c.character_name }}</strong><span>{{ characterCardRuleName(c, t('unboundRule')) }} · {{ c.race }} · {{ c.class }}</span>
      </button>
      <p v-if="!cards.length" class="muted">{{ t('emptyCharacterLibrary') }}</p>
    </section>
  </div>

  <div v-if="showWorldSwitch" class="modal" @click.self="emit('close-world-switch')">
    <section class="dialog world-switch-dialog">
      <header><h2>{{ t('switchWorldTitle') }}</h2><button @click="emit('close-world-switch')">×</button></header>
      <p>{{ t('currentWorldBinding', { id: currentWorldId || t('notBound') }) }}</p>
      <div class="world-switch-list">
        <button
          v-for="w in worldCandidates"
          :key="w.id"
          class="world-choice"
          :class="{ active: w.id === currentWorldId }"
          @click="emit('switch-world', w.id)"
        >
          <strong>{{ w.name }}</strong>
          <span>{{ w.source }}<template v-if="w.default_rule"> · {{ w.default_rule }}</template><template v-if="w.entry_count !== undefined"> · {{ t('entriesCount', { count: w.entry_count }) }}</template></span>
          <small>{{ w.description || w.id }}</small>
        </button>
        <p v-if="!worldCandidates.length" class="muted">{{ t('noWorldCandidates') }}</p>
      </div>
    </section>
  </div>

  <Modal v-if="isGm && showGameSettings" :title="t('gameSettings')" @close="emit('close-game-settings')">
    <label>{{ t('rewardPolicyMode') }}
      <select :value="rewardPolicyMode" @change="onRewardModeChange">
        <option value="">{{ t('rewardPolicyFollowDefault') }}</option>
        <option value="auto_small_cash">{{ t('rewardPolicyAutoSmallCash') }}</option>
        <option value="gm_confirm">{{ t('rewardPolicyGmConfirm') }}</option>
      </select>
    </label>
    <label v-if="rewardPolicyMode === 'auto_small_cash'">{{ t('rewardPolicyCap') }}{{ economyEditableUnitSuffix }}<input type="text" inputmode="decimal" :value="rewardPolicyCap" :placeholder="t('rewardPolicyCapPlaceholder')" @input="onRewardCapInput"></label>
    <label>{{ t('awayPolicy') }}
      <select :value="awayPolicyInput" @change="onAwayPolicyChange">
        <option value="pause">{{ t('awayPolicyPause') }}</option>
        <option value="ai_takeover">{{ t('awayPolicyAiTakeover') }}</option>
      </select>
    </label>
    <p class="muted">{{ t('awayPolicyHelp') }}</p>
    <div class="actions">
      <button @click="emit('close-game-settings')">{{ t('cancel') }}</button>
      <button class="primary" @click="emit('save-game-settings')">{{ t('saveAction') }}</button>
    </div>
  </Modal>
</template>

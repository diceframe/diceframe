<script setup lang="ts">
import type { GameDetail, LogEntry, PlayerSeat } from '@/api/types'
import type { JsonRecord } from '@/features/rulesets/api'
import type { CurrencySystem } from '@/lib/currency'
import PlayAuxModals from './PlayAuxModals.vue'
import PlayToolsModals from './PlayToolsModals.vue'
import RulesetPlayDrawer from '@/features/rulesets/RulesetPlayDrawer.vue'
import PlayDeepPanelsModal, { type DeepWorkbenchTab } from '@/features/play-panels/PlayDeepPanelsModal.vue'
import PlayPaymentProposalModal from '@/features/play-panels/PlayPaymentProposalModal.vue'
import ChoiceDialogs from '@/features/views/game/ChoiceDialogs.vue'

defineProps<{
  gameKey: string
  game: GameDetail | null
  ruleAttrs: Array<Record<string, unknown>>
  gameLog: LogEntry[]
  players: PlayerSeat[]
  activeUserId: string
  authenticatedActorId?: string
  isGm: boolean
  readonly?: boolean
  roundNumber?: number
  roomPasswordMode: 'verify' | 'manage'
  sceneBackdropUrl: string
  gmTitle: string
  deepWorkbenchTab: DeepWorkbenchTab
  currencySystem?: CurrencySystem | null
  currencyFallbackLabel?: string
  latestRound?: number
  paymentModalConfig?: {
    selfCheckout?: boolean
    payerUid?: string
    items?: string[]
  }
  applyGameplayPayload: (gp: JsonRecord | null) => void
}>()

const emit = defineEmits<{
  refresh: []
  'open-room-password': []
  'password-verified': []
  'open-fullscreen': []
}>()

const rollOpen = defineModel<boolean>('rollOpen', { required: true })
const askGmOpen = defineModel<boolean>('askGmOpen', { required: true })
const directorOpen = defineModel<boolean>('directorOpen', { required: true })
const recapOpen = defineModel<boolean>('recapOpen', { required: true })
const inviteOpen = defineModel<boolean>('inviteOpen', { required: true })
const prefsOpen = defineModel<boolean>('prefsOpen', { required: true })
const roomPasswordOpen = defineModel<boolean>('roomPasswordOpen', { required: true })
const lorebookSelectOpen = defineModel<boolean>('lorebookSelectOpen', { required: true })
const storyboardOpen = defineModel<boolean>('storyboardOpen', { required: true })
const manualRollsOpen = defineModel<boolean>('manualRollsOpen', { required: true })
const storyPortraitsOpen = defineModel<boolean>('storyPortraitsOpen', { required: true })
const sceneImageOpen = defineModel<boolean>('sceneImageOpen', { required: true })
const editingPlayer = defineModel<PlayerSeat | null>('editingPlayer', { required: true })
const dossierPlayer = defineModel<PlayerSeat | null>('dossierPlayer', { required: true })
const rulesetDrawerOpen = defineModel<boolean>('rulesetDrawerOpen', { required: true })
const deepWorkbenchOpen = defineModel<boolean>('deepWorkbenchOpen', { required: true })
const paymentModalOpen = defineModel<boolean>('paymentModalOpen', { required: true })
</script>

<template>
  <!-- Focused Play Modals -->
  <PlayToolsModals
    v-model:roll-open="rollOpen"
    v-model:ask-gm-open="askGmOpen"
    v-model:director-open="directorOpen"
    v-model:recap-open="recapOpen"
    v-model:invite-open="inviteOpen"
    :game-key="gameKey"
    :run-id="game?.run_id"
    :gm-title="gmTitle"
    :active-user-id="activeUserId"
    :is-gm="isGm"
    :readonly="readonly"
    :round-number="roundNumber"
    :log="gameLog"
    :has-room-password="Boolean(game?.has_room_password)"
    :solo-mode="Boolean(game?.solo_mode)"
    @refresh="emit('refresh')"
  />

  <PlayAuxModals
    v-model:prefs-open="prefsOpen"
    v-model:room-password-open="roomPasswordOpen"
    v-model:lorebook-select-open="lorebookSelectOpen"
    v-model:storyboard-open="storyboardOpen"
    v-model:manual-rolls-open="manualRollsOpen"
    v-model:story-portraits-open="storyPortraitsOpen"
    v-model:scene-image-open="sceneImageOpen"
    v-model:editing-player="editingPlayer"
    v-model:dossier-player="dossierPlayer"
    :game-key="gameKey" :rule-attrs="ruleAttrs"
    :game="game"
    :log="gameLog"
    :players="players"
    :active-user-id="activeUserId"
    :is-gm="isGm"
    :readonly="readonly"
    :room-password-mode="roomPasswordMode"
    :scene-backdrop-url="sceneBackdropUrl"
    @refresh="emit('refresh')"
    @open-room-password="emit('open-room-password')"
    @password-verified="emit('password-verified')"
  />

  <RulesetPlayDrawer
    v-model:open="rulesetDrawerOpen"
    :game-key="gameKey"
    :rule-id="String(game?.rule_id || '')"
    :players="players"
    :active-user-id="activeUserId"
    :is-gm="isGm"
    :run-id="game?.run_id || ''"
    :world-name="String(game?.world_name || '')" :scene-name="String(game?.scene || game?.world_name || '')"
    @gameplay-updated="applyGameplayPayload"
    @open-fullscreen="emit('open-fullscreen')"
    @refresh="emit('refresh')"
  />

  <PlayDeepPanelsModal
    v-model:open="deepWorkbenchOpen"
    :game-key="gameKey"
    :game="game"
    :players="players"
    :active-user-id="authenticatedActorId || activeUserId"
    :is-gm="isGm"
    :initial-tab="deepWorkbenchTab"
    :currency-system="currencySystem"
    :currency-fallback-label="currencyFallbackLabel"
    :latest-round="latestRound"
    @refresh="emit('refresh')"
    @open-storyboard="storyboardOpen = true"
  />

  <PlayPaymentProposalModal
    v-model:open="paymentModalOpen"
    :game-key="gameKey"
    :players="players"
    :active-user-id="activeUserId"
    :currency-system="currencySystem"
    :currency-fallback-label="currencyFallbackLabel"
    :self-checkout="Boolean(paymentModalConfig?.selfCheckout)"
    :initial-payer-uid="paymentModalConfig?.payerUid || ''"
    :initial-items="paymentModalConfig?.items || []"
    @refresh="emit('refresh')"
  />

  <ChoiceDialogs :game-key="gameKey" @updated="emit('refresh')" />
</template>

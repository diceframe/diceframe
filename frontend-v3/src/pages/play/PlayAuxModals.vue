<script setup lang="ts">
import type { GameDetail, LogEntry, PlayerSeat } from '@/api/types'
import CurrentRoundImageModal from './CurrentRoundImageModal.vue'
import GameLorebookSelectionModal from './GameLorebookSelectionModal.vue'
import ManualRollsPanel from './ManualRollsPanel.vue'
import PlayCharacterModal from './PlayCharacterModal.vue'
import PlayPreferencesModal from './PlayPreferencesModal.vue'
import RoomPasswordDialog from './RoomPasswordDialog.vue'
import StoryPortraitsModal from './StoryPortraitsModal.vue'

defineProps<{
  gameKey: string
  game: GameDetail | null
  log: LogEntry[]
  players: PlayerSeat[]
  activeUserId: string
  isGm: boolean
  roomPasswordMode: 'verify' | 'manage'
}>()

const emit = defineEmits<{
  refresh: []
  'open-room-password': []
  'password-verified': []
}>()

const prefsOpen = defineModel<boolean>('prefsOpen', { required: true })
const roomPasswordOpen = defineModel<boolean>('roomPasswordOpen', { required: true })
const lorebookSelectOpen = defineModel<boolean>('lorebookSelectOpen', { required: true })
const storyboardOpen = defineModel<boolean>('storyboardOpen', { required: true })
const manualRollsOpen = defineModel<boolean>('manualRollsOpen', { required: true })
const storyPortraitsOpen = defineModel<boolean>('storyPortraitsOpen', { required: true })
const editingPlayer = defineModel<PlayerSeat | null>('editingPlayer', { required: true })
</script>

<template>
  <PlayPreferencesModal
    v-model:open="prefsOpen"
    :game-key="gameKey"
    :is-gm="isGm"
    @refresh="emit('refresh')"
    @open-room-password="emit('open-room-password')"
  />

  <RoomPasswordDialog
    v-model:open="roomPasswordOpen"
    :game-key="gameKey"
    :mode="roomPasswordMode"
    :has-password="Boolean(game?.has_room_password)"
    @verified="emit('password-verified')"
    @changed="emit('refresh')"
  />

  <GameLorebookSelectionModal v-model:open="lorebookSelectOpen" :game-key="gameKey" @changed="emit('refresh')" />

  <CurrentRoundImageModal
    v-model:open="storyboardOpen"
    :game-key="gameKey"
    :game="game"
    :log="log"
    :players="players"
    @generated="emit('refresh')"
  />

  <ManualRollsPanel
    v-model:open="manualRollsOpen"
    :game-key="gameKey"
    :run-id="game?.run_id"
    :actor-id="activeUserId"
    :is-gm="isGm"
    :players="players"
    @refresh="emit('refresh')"
  />

  <StoryPortraitsModal
    v-model:open="storyPortraitsOpen"
    :game-key="gameKey"
    :rule-id="String(game?.rule_id || '')"
    @refresh="emit('refresh')"
  />

  <PlayCharacterModal
    :open="Boolean(editingPlayer)"
    :game-key="gameKey"
    :rule-id="String(game?.rule_id || '')"
    :player="editingPlayer"
    :is-gm="isGm"
    @close="editingPlayer = null"
    @refresh="emit('refresh')"
  />
</template>

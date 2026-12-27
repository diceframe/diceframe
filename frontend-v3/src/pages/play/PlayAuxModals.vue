<script setup lang="ts">
import { computed } from 'vue'
import type { GameDetail, LogEntry, PlayerSeat } from '@/api/types'
import CharacterFullDossierModal from './CharacterFullDossierModal.vue'
import CurrentRoundImageModal from './CurrentRoundImageModal.vue'
import GameLorebookSelectionModal from './GameLorebookSelectionModal.vue'
import ManualRollsPanel from './ManualRollsPanel.vue'
import PlayCharacterModal from './PlayCharacterModal.vue'
import PlayPreferencesModal from './PlayPreferencesModal.vue'
import PlaySceneImageModal from './PlaySceneImageModal.vue'
import RoomPasswordDialog from './RoomPasswordDialog.vue'
import StoryPortraitsModal from './StoryPortraitsModal.vue'

const props = defineProps<{
  gameKey: string
  game: GameDetail | null
  ruleAttrs?: Array<Record<string, unknown>>
  log: LogEntry[]
  players: PlayerSeat[]
  activeUserId: string
  isGm: boolean
  readonly?: boolean
  roomPasswordMode: 'verify' | 'manage'
  sceneBackdropUrl?: string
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
const sceneImageOpen = defineModel<boolean>('sceneImageOpen', { required: true })
const editingPlayer = defineModel<PlayerSeat | null>('editingPlayer', { required: true })
const dossierPlayer = defineModel<PlayerSeat | null>('dossierPlayer', { required: true })
const liveDossierPlayer = computed(() => {
  const cur = dossierPlayer.value
  if (!cur) return null
  return props.players.find(p => p.user_id === cur.user_id) || cur
})
</script>

<template>
  <PlayPreferencesModal
    v-model:open="prefsOpen"
    :game-key="gameKey"
    :is-gm="isGm"
    :readonly="readonly"
    @refresh="emit('refresh')"
    :solo="Boolean(game?.solo_mode && game?.play_mode !== 'gal')"
    :has-ai="players.some(seat => seat.control?.mode === 'ai')"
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
    :game="game"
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

  <PlaySceneImageModal
    :open="sceneImageOpen"
    :game="game"
    :preview-url="sceneBackdropUrl"
    @close="sceneImageOpen = false"
    @saved="emit('refresh')"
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

  <CharacterFullDossierModal
    :open="Boolean(liveDossierPlayer)"
    :game-key="gameKey"
    :game="game"
    :player="liveDossierPlayer"
    :rule-attrs="ruleAttrs"
    :active-user-id="activeUserId"
    :is-gm="isGm"
    :readonly="readonly"
    @close="dossierPlayer = null"
    @edit="(p) => { dossierPlayer = null; editingPlayer = p }"
    @refresh="emit('refresh')"
  />
</template>

<script setup lang="ts">
import type { LogEntry } from '@/api/types'
import InviteShareModal from '@/components/common/InviteShareModal.vue'
import PlayKpDialog from './PlayKpDialog.vue'
import PlayDirectorSteerModal from './PlayDirectorSteerModal.vue'
import PlayFreeRollModal from './PlayFreeRollModal.vue'
import PlayStoryRecapModal from './PlayStoryRecapModal.vue'

withDefaults(defineProps<{
  gameKey: string
  runId?: string
  gmTitle: string
  activeUserId?: string
  isGm?: boolean
  readonly?: boolean
  roundNumber?: number
  log?: LogEntry[]
  hasRoomPassword?: boolean
  soloMode?: boolean
  rollOpen: boolean
  askGmOpen: boolean
  directorOpen: boolean
  recapOpen: boolean
  inviteOpen: boolean
}>(), { isGm: false, readonly: false, hasRoomPassword: false, soloMode: false })

const emit = defineEmits<{
  'update:rollOpen': [v: boolean]
  'update:askGmOpen': [v: boolean]
  'update:directorOpen': [v: boolean]
  'update:recapOpen': [v: boolean]
  'update:inviteOpen': [v: boolean]
  refresh: []
}>()
</script>

<template>
  <!-- Interactive 2.5D Polyhedron Dice Tray + Pending Checks Modal -->
  <PlayFreeRollModal
    :open="rollOpen"
    :game-key="gameKey"
    :run-id="runId"
    :active-user-id="activeUserId"
    :is-gm="isGm"
    :readonly="readonly"
    @close="emit('update:rollOpen', false)"
    @refresh="emit('refresh')"
  />

  <PlayKpDialog
    :open="askGmOpen"
    :game-key="gameKey"
    :gm-title="gmTitle"
    :active-user-id="activeUserId"
    :round-number="roundNumber"
    :readonly="readonly"
    @update:open="emit('update:askGmOpen', $event)"
    @shared="emit('refresh')"
  />

  <!-- Director Steer Modal (GM Only) -->
  <PlayDirectorSteerModal
    :open="directorOpen"
    :game-key="gameKey"
    :is-gm="isGm"
    @close="emit('update:directorOpen', false)"
    @refresh="emit('refresh')"
  />

  <!-- Story Recap Modal -->
  <PlayStoryRecapModal
    :open="recapOpen"
    :game-key="gameKey"
    :log="log"
    @close="emit('update:recapOpen', false)"
    @refresh="emit('refresh')"
  />

  <!-- Multiplayer Invite & Room Password Modal (P1-05) -->
  <InviteShareModal
    :open="inviteOpen"
    :game-key="gameKey"
    :has-room-password="hasRoomPassword"
    :show-room-password-controls="isGm"
    :solo-mode="soloMode"
    @update:open="emit('update:inviteOpen', $event)"
    @password-changed="emit('refresh')"
    @mode-changed="emit('refresh')"
  />
</template>

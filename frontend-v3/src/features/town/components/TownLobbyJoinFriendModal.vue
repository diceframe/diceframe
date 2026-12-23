<script setup lang="ts">
import { useTownStore } from '../store'
import TownIcon from './TownIcon.vue'

const joinCode = defineModel<string>('joinCode', { required: true })
const joinError = defineModel<string>('joinError', { required: true })
const emit = defineEmits<{ close: []; submit: [] }>()

const store = useTownStore()
</script>

<template>
  <!-- Join Friend Modal -->
  <div class="town-overlay-backdrop" @click.self="emit('close')">
    <div class="tw-card lb-join-modal">
      <h3><TownIcon name="users" :size="17" /> {{ store.copy.lobbyJoinFriend }}</h3>
      <p class="lb-join-hint">{{ store.copy.lobbyJoinHint }}</p>
      <input
        v-model="joinCode"
        class="town-input"
        :placeholder="store.copy.lobbyShareCodePlaceholder"
        @input="joinError = ''"
        @keyup.enter="emit('submit')"
      />
      <p v-if="joinError" class="lb-join-error">{{ joinError }}</p>
      <div class="lb-join-foot">
        <button data-df-ui="town" class="town-btn" @click="emit('close')">
          {{ store.copy.lobbyCancel }}
        </button>
        <button data-df-ui="town" class="town-btn town-btn-green" @click="emit('submit')">
          {{ store.copy.lobbyJoinAction }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* ── Join Friend Modal ── */
.lb-join-modal {
  width: min(440px, 92vw);
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.lb-join-modal h3 {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 7px;
}

.lb-join-hint {
  margin: 0;
  font-size: 13px;
  color: var(--tw-parchment-muted);
}

.lb-join-error {
  margin: 0;
  font-size: 12px;
  font-weight: 700;
  color: var(--tw-crimson);
}

.lb-join-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>

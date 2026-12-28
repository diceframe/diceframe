<script setup lang="ts">
import { useRouter } from 'vue-router'
import { useTownStore } from '../store'
import TownIcon from './TownIcon.vue'

defineProps<{ aiReady: boolean }>()
const emit = defineEmits<{ openJoin: [] }>()

const store = useTownStore()
const router = useRouter()
</script>

<template>
  <!-- Clean, restrained top navigation bar -->
  <header class="lb-top">
    <div class="lb-top-left">
      <button
        data-df-ui="town"
        class="lb-ghost-btn"
        :aria-label="store.copy.backToDiceframe"
        :title="store.copy.backToDiceframe"
        @click="router.push({ name: 'overview' })"
      >
        <TownIcon name="back" :size="14" />
        <span class="lb-btn-text">{{ store.copy.backToDiceframe }}</span>
      </button>
      <span class="lb-top-divider" />
      <div class="lb-brand">
        <span class="lb-brand-emblem" />
        <strong>{{ store.copy.v2.lobbyBrandV3Title }}</strong>
        <span class="lb-brand-sub">{{ store.copy.v2.lobbyBrandV3Sub }}</span>
      </div>
    </div>

    <div class="lb-top-actions">
      <button
        data-df-ui="town"
        class="lb-ghost-btn"
        :aria-label="aiReady ? store.copy.v2.lobbyAiOnline : store.copy.v2.lobbyAiOffline"
        :title="aiReady ? store.copy.v2.lobbyAiOnline : store.copy.v2.lobbyAiOffline"
        @click="store.aiSetupOpen = true"
      >
        <span class="lb-status-dot" :class="{ online: aiReady }" />
        <span class="lb-btn-text">{{ aiReady ? store.copy.v2.lobbyAiOnline : store.copy.v2.lobbyAiOffline }}</span>
      </button>
      <button
        data-df-ui="town"
        class="lb-ghost-btn"
        :aria-label="store.copy.lobbyJoinFriend"
        :title="store.copy.lobbyJoinFriend"
        @click="emit('openJoin')"
      >
        <TownIcon name="users" :size="14" />
        <span class="lb-btn-text">{{ store.copy.lobbyJoinFriend }}</span>
      </button>
      <button
        data-df-ui="town"
        class="lb-ghost-btn"
        :aria-label="store.uiTheme === 'obsidian' ? store.copy.v4.themeParchment : store.copy.v4.themeObsidian"
        :title="store.uiTheme === 'obsidian' ? store.copy.v4.themeParchment : store.copy.v4.themeObsidian"
        @click="store.setUiTheme(store.uiTheme === 'obsidian' ? 'parchment' : 'obsidian')"
      >
        <TownIcon :name="store.uiTheme === 'obsidian' ? 'sun' : 'moon'" :size="14" />
        <span class="lb-btn-text">{{ store.uiTheme === 'obsidian' ? store.copy.v4.themeParchment : store.copy.v4.themeObsidian }}</span>
      </button>
    </div>
  </header>
</template>

<style scoped>
/* ── Top Navigation Bar ── */
.lb-top {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 210;
  height: 56px;
  padding: 0 clamp(16px, 3vw, 32px);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  background: rgba(12, 15, 24, 0.76);
  backdrop-filter: blur(16px);
  border-bottom: 1px solid var(--tw-brass-dim);
}

.lb-top-left {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.lb-top-divider {
  width: 1px;
  height: 18px;
  background: var(--tw-brass-dim);
  flex-shrink: 0;
}

.lb-brand {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}

.lb-brand-emblem {
  width: 9px;
  height: 9px;
  border-radius: 2px;
  transform: rotate(45deg);
  background: linear-gradient(135deg, #f3d285, #b68436);
  box-shadow: 0 0 10px rgba(212, 166, 86, 0.65);
  align-self: center;
  flex-shrink: 0;
}

.lb-brand strong {
  font-size: 15.5px;
  font-weight: 800;
  letter-spacing: 0.04em;
  color: var(--tw-parchment);
  white-space: nowrap;
}

.lb-brand-sub {
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
}

.lb-top-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.lb-ghost-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border-radius: 9px;
  border: 1px solid var(--tw-brass-dim);
  background: rgba(255, 255, 255, 0.04);
  color: var(--tw-parchment);
  font-family: inherit;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease, transform 0.12s ease;
}

.lb-ghost-btn:hover {
  background: var(--tw-brass-faint);
  border-color: var(--tw-brass-bright);
  transform: translateY(-1px);
}

.lb-status-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #f59e0b;
  box-shadow: 0 0 8px rgba(245, 158, 11, 0.6);
  flex-shrink: 0;
}

.lb-status-dot.online {
  background: #34d399;
  box-shadow: 0 0 8px rgba(52, 211, 153, 0.7);
}

@media (max-width: 960px) {
  .lb-brand-sub {
    display: none;
  }
}

@media (max-width: 600px) {
  .lb-ghost-btn .lb-btn-text {
    display: none;
  }
  .lb-ghost-btn {
    padding: 0 9px;
  }
}
</style>

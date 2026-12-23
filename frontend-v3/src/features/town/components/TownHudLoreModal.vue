<script setup lang="ts">
import { computed } from 'vue'
import { useTownStore } from '../store'
import { useTownHudScenario } from '../composables/useTownHudScenario'
import TownIcon from './TownIcon.vue'

const store = useTownStore()
const town = computed(() => store.activeTown)
const { clues, unlockedClueCount } = useTownHudScenario()
</script>

<template>
    <Teleport to=".town-screen">
      <div
        v-if="town && store.worldIntroOpen"
        class="town-overlay-backdrop"
        @click.self="store.worldIntroOpen = false"
      >
        <div class="tw-card tw-lore-modal">
          <div class="tw-modal-head">
            <div>
              <h3>{{ town.scenario?.title || town.name }}</h3>
              <p class="tw-modal-sub">{{ store.copy.v2.worldIntroTitle }}</p>
            </div>
            <button data-df-ui="town" class="town-btn" @click="store.worldIntroOpen = false">
              <TownIcon name="close" :size="15" />
            </button>
          </div>

          <p class="tw-scenario-hook">
            {{ town.scenario?.hook || town.welcomeBanner?.text }}
          </p>

          <div v-if="town.scenario?.phases?.length" class="tw-phase-track">
            <span
              v-for="(p, idx) in town.scenario.phases"
              :key="p"
              class="tw-phase-pill"
              :class="{ active: idx === (town.scenario?.phaseIndex ?? 0) }"
            >
              {{ p }}
            </span>
          </div>

          <div v-if="clues.length" class="tw-clues-section">
            <h4>{{ store.copy.v2.cluesTitle }} ({{ unlockedClueCount }}/{{ clues.length }})</h4>
            <div class="tw-clue-list">
              <div v-for="c in clues" :key="c.id" class="tw-clue-card" :class="{ unlocked: c.unlocked }">
                <div class="tw-clue-title">{{ c.unlocked ? c.title : '???' }}</div>
                <p>{{ c.unlocked ? c.detail : store.copy.v2.cluesLocked }}</p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Teleport>
</template>

<style scoped>
/* ===== LORE & CLUES MODAL ===== */
.tw-lore-modal {
  width: min(580px, 92vw);
  max-height: 82vh;
  overflow-y: auto;
  padding: 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.tw-modal-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.tw-modal-head h3 {
  margin: 0;
  font-size: 19px;
}
.tw-modal-sub {
  margin: 3px 0 0;
  font-size: 12px;
  color: var(--tw-parchment-dim);
}

.tw-scenario-hook {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--tw-parchment);
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--tw-input-bg);
  border-left: 3px solid var(--tw-brass);
}

.tw-phase-track {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.tw-phase-pill {
  padding: 4px 10px;
  border-radius: 99px;
  font-size: 11.5px;
  font-weight: 700;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-parchment-dim);
}
.tw-phase-pill.active {
  background: var(--tw-brass-faint);
  border-color: var(--tw-brass);
  color: var(--tw-brass-bright);
}

.tw-clues-section h4 {
  margin: 0 0 10px;
  font-size: 14px;
  color: var(--tw-brass-bright) !important;
}

.tw-clue-list {
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.tw-clue-card {
  padding: 10px 13px;
  border-radius: 10px;
  background: var(--tw-input-bg);
  border: 1px dashed var(--tw-brass-dim);
}
.tw-clue-card.unlocked {
  border-style: solid;
  border-color: var(--tw-brass);
  background: var(--tw-brass-faint);
}
.tw-clue-title {
  font-size: 13px;
  font-weight: 800;
  color: var(--tw-parchment);
  margin-bottom: 4px;
}
.tw-clue-card p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--tw-parchment-muted);
}

button {
  pointer-events: auto;
}
.tw-lore-modal {
  pointer-events: auto;
}
</style>

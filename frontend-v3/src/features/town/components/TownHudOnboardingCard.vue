<script setup lang="ts">
import { useTownStore } from '../store'
import { useTownHudScenario } from '../composables/useTownHudScenario'

const store = useTownStore()
const { activeScenarioHud } = useTownHudScenario()
</script>

<template>
      <div v-if="!store.onboardingDismissed" class="tw-onboard-card tw-glass-dark">
        <div class="tw-onboard-head">
          <strong>{{ store.copy.v4.onboardingTitle }}</strong>
          <button data-df-ui="town" class="tw-scale-chip" @click="store.dismissOnboarding()">
            {{ store.copy.v4.onboardingDismissBtn }}
          </button>
        </div>
        <ul class="tw-onboard-list">
          <li v-for="(stepText, idx) in activeScenarioHud.onboardingSteps" :key="idx">{{ stepText }}</li>
        </ul>
      </div>
</template>

<style scoped>
.tw-onboard-card {
  margin-top: 8px;
  width: min(390px, 82vw);
  padding: 10px 13px;
  border-radius: 12px;
  pointer-events: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.tw-onboard-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
}
.tw-onboard-list {
  margin: 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 11.5px;
  line-height: 1.45;
  color: var(--tw-parchment-muted);
}

button {
  pointer-events: auto;
}
</style>

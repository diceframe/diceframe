<script setup lang="ts">
import { useTownStore } from '../store'
import TownIcon from './TownIcon.vue'

const store = useTownStore()
</script>

<template>
  <div v-if="store.pendingContract" class="contract-backdrop" @click.self="store.pendingContract = null">
    <div class="town-parchment contract-scroll">
      <div class="contract-header">
        <span class="contract-seal"><TownIcon name="scroll" :size="12" /> {{ store.copy.contractSeal }}</span>
        <h3>{{ store.copy.contractHeader }}</h3>
      </div>

      <div class="contract-body">
        <div class="contract-title">{{ store.pendingContract.title }}</div>
        <div class="contract-field">
          <label>{{ store.copy.contractTermsLabel }}</label>
          <p>{{ store.pendingContract.terms }}</p>
        </div>
        <div class="contract-stats">
          <div class="contract-stat-box">
            <span>{{ store.copy.contractPayoutLabel }}</span>
            <strong>+{{ store.pendingContract.dailyPayoutGold }} G</strong>
          </div>
          <div class="contract-stat-box">
            <span>{{ store.copy.contractDurationLabel }}</span>
            <strong>{{ store.pendingContract.days }} d</strong>
          </div>
        </div>
      </div>

      <div class="contract-actions">
        <button data-df-ui="town" class="town-btn town-btn-wood" @click="store.pendingContract = null">
          {{ store.copy.contractDecline }}
        </button>
        <button data-df-ui="town" class="town-btn town-btn-green" @click="store.signPendingContract()">
          <TownIcon name="scroll" :size="15" /> {{ store.copy.contractSign }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.contract-backdrop {
  position: fixed;
  inset: 0;
  z-index: 360;
  display: grid;
  place-items: center;
  background: rgba(16, 9, 4, 0.62);
  backdrop-filter: blur(3px);
}

.contract-scroll {
  width: min(460px, 92vw);
  padding: 22px 24px;
}

.contract-header {
  text-align: center;
  border-bottom: 2px dashed #b28752;
  padding-bottom: 12px;
}

.contract-seal {
  display: inline-block;
  padding: 3px 10px;
  border-radius: 999px;
  background: #8f261e;
  color: #fff3d6;
  font-size: 11px;
  font-weight: 700;
  margin-bottom: 6px;
}

.contract-header h3 {
  margin: 0;
  font-size: 19px;
  color: #3c210f;
}

.contract-body {
  padding: 16px 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.contract-title {
  font-size: 16px;
  font-weight: 800;
  color: #5b3315;
}

.contract-field label {
  font-size: 12px;
  font-weight: 700;
  color: #7c512d;
}

.contract-field p {
  margin: 4px 0 0;
  font-size: 14px;
  line-height: 1.55;
}

.contract-stats {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.contract-stat-box {
  padding: 10px 12px;
  border-radius: 8px;
  background: rgba(124, 79, 44, 0.12);
  border: 1px solid #c39a62;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.contract-stat-box span {
  font-size: 11px;
  color: #754d2b;
}

.contract-stat-box strong {
  font-size: 18px;
  color: #2d5a27;
}

.contract-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding-top: 8px;
}
</style>

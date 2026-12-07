<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { useTownStore } from '../store'
import TownIcon from './TownIcon.vue'

const store = useTownStore()
const router = useRouter()

const ending = computed(() => store.activeTown?.endingState ?? null)

const endingCopy = computed(() => {
  const key = ending.value?.endingKey
  if (key === 'true_culprit_caught') return store.copy.v4.endingTrueCulprit
  if (key === 'lucky_arrest') return store.copy.v4.endingLuckyArrest
  if (key === 'wrong_accusation') return store.copy.v4.endingWrongAccusation
  if (key === 'peaceful_pact') return store.copy.v4.endingPeacefulPact
  return store.copy.v4.endingCulpritEscaped
})

const motiveLabel = computed(() => {
  const k = ending.value?.motiveKey || ''
  return store.copy.v4.motiveKeys[k] || k
})

async function forkFromEnding() {
  const createdId = await store.forkCurrentTimeline()
  store.endingModalOpen = false
  if (createdId) {
    void router.push({ name: 'town-play', params: { worldId: createdId } })
  }
}
</script>

<template>
  <div v-if="store.endingModalOpen && ending" class="town-overlay-backdrop" @click.self="store.endingModalOpen = false">
    <div class="tw-card ending-scroll">
      <div class="ending-crest">
        <TownIcon name="sparkles" :size="24" />
        <span>{{ store.copy.v4.endingModalTitle }}</span>
      </div>
      <h2>{{ endingCopy.title }}</h2>
      <p class="ending-body">{{ endingCopy.body }}</p>

      <div class="ending-truth-box">
        <strong>{{ store.copy.v4.endingTruthReveal(ending.culpritNpcName, motiveLabel) }}</strong>
        <p v-if="ending.motiveNote" class="ending-note">{{ ending.motiveNote }}</p>
      </div>

      <div class="ending-stats">
        {{ store.copy.v4.endingStatsLine(ending.cluesDiscovered, ending.cluesTotal, ending.checksTaken, ending.day) }}
      </div>

      <div class="ending-actions">
        <button data-df-ui="town" class="town-btn town-btn-indigo" @click="forkFromEnding">
          <TownIcon name="seed" :size="14" />
          <span>{{ store.copy.v4.endingForkBtn }}</span>
        </button>
        <button data-df-ui="town" class="town-btn town-btn-brass" @click="store.endingModalOpen = false">
          <TownIcon name="play" :size="14" />
          <span>{{ store.copy.v4.endingContinueBtn }}</span>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ending-scroll {
  width: min(560px, 92vw);
  padding: 28px 26px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 14px;
}
.ending-crest {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.1em;
  color: var(--tw-brass);
  text-transform: uppercase;
}
.ending-scroll h2 {
  margin: 0;
  font-size: 24px;
}
.ending-body {
  margin: 0;
  font-size: 14px;
  line-height: 1.65;
  color: var(--tw-parchment-muted);
}
.ending-truth-box {
  width: 100%;
  padding: 13px 16px;
  border-radius: 12px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13.5px;
}
.ending-note {
  margin: 0;
  font-size: 12.5px;
  color: var(--tw-parchment-muted);
  font-style: italic;
}
.ending-stats {
  font-size: 12.5px;
  color: var(--tw-parchment-dim);
}
.ending-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: center;
  margin-top: 6px;
}
</style>

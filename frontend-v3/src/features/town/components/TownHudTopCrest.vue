<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { useTownStore } from '../store'
import { formatTownClock, townClockWeatherIcon } from '../composables/townHudHelpers'
import { useTownHudScenario } from '../composables/useTownHudScenario'
import TownIcon from './TownIcon.vue'
import TownHudOnboardingCard from './TownHudOnboardingCard.vue'

const store = useTownStore()
const router = useRouter()
const trpgFeedOpen = defineModel<boolean>('trpgFeedOpen', { default: false })

const {
  werewolfState,
  werewolfAliveCount,
  battleRoyaleState,
  councilVoteState,
  relicHuntState,
  currentPhaseText,
  doomClock,
  hasEnding,
} = useTownHudScenario()

const clockDisplay = computed(() => formatTownClock(store.activeTown))
const clockWeatherIcon = computed(() => townClockWeatherIcon(store.activeTown))
const timelineFrames = computed(() => store.activeTown?.timelineHistory ?? [])

function goBackLobby() {
  store.stopSimulationLoop()
  void router.push('/town')
}

function cycleSpeed() {
  const nextSpeed = store.timeSpeed === 0.5 ? 1 : store.timeSpeed === 1 ? 2 : 0.5
  store.setSimulationSpeed(nextSpeed)
}

function openScenarioFeed() {
  trpgFeedOpen.value = true
  store.sidePanelCollapsed = true
}
</script>

<template>
    <div v-if="store.activeTown" class="tw-corner-tl">
      <div class="tw-crest-cluster tw-glass-dark">
        <button
          data-df-ui="town"
          class="tw-shield-btn"
          :title="store.copy.v2.backToLobbyBtn"
          @click="goBackLobby"
        >
          <TownIcon name="arrow-left" :size="15" />
        </button>

        <div class="tw-crest-meta">
          <div class="tw-crest-title-row">
            <strong class="tw-crest-name">{{ store.activeTown.name }}</strong>
            <span v-if="currentPhaseText" class="tw-act-badge">{{ currentPhaseText }}</span>
          </div>
          <div class="tw-crest-clock-row">
            <span class="tw-clock-readout">
              <TownIcon :name="clockWeatherIcon" :size="12" />
              {{ store.copy.dayFormat(1, store.copy.seasons[store.activeTown.season], store.activeTown.day) }} · {{ clockDisplay }}
            </span>
            <span
              v-if="werewolfState"
              class="tw-doom-pill rising"
              @click="openScenarioFeed"
            >
              <TownIcon name="moon" :size="11" />
              {{ store.copy.v4.werewolfAliveCount(werewolfAliveCount, werewolfState.seats.length) }}
            </span>
            <span
              v-else-if="battleRoyaleState"
              class="tw-doom-pill critical"
              @click="openScenarioFeed"
            >
              <TownIcon name="compass" :size="11" />
              {{ store.copy.v4.battleRoyaleTideLabel(battleRoyaleState.tideRing, battleRoyaleState.maxRings) }}
            </span>
            <span
              v-else-if="councilVoteState"
              class="tw-doom-pill rising"
              @click="openScenarioFeed"
            >
              <TownIcon name="scroll" :size="11" />
              {{ store.copy.v4.scenarioKinds.council_vote.title }}
            </span>
            <span
              v-else-if="relicHuntState"
              class="tw-doom-pill rising"
              @click="openScenarioFeed"
            >
              <TownIcon name="sparkles" :size="11" />
              {{ store.copy.v4.relicHolderLabel }}: {{ relicHuntState.holderName }}
            </span>
            <span
              v-else-if="doomClock && doomClock.enabled && doomClock.remaining > 0 && !hasEnding"
              class="tw-doom-pill"
              :class="doomClock.urgency"
              @click="store.openDiceCheck()"
            >
              <TownIcon name="dice" :size="11" />
              {{ store.copy.v4.doomClockRemaining(doomClock.remaining, doomClock.total) }}
            </span>
            <span v-else-if="!hasEnding" class="tw-aquarium-pill">
              {{ store.copy.v4.aquariumBadge }}
            </span>
            <button
              v-if="hasEnding"
              data-df-ui="town"
              class="tw-ending-pill"
              @click="store.endingModalOpen = true"
            >
              <TownIcon name="scroll" :size="11" />
              {{ store.copy.v4.endingModalTitle }}
            </button>
          </div>
        </div>

        <div class="tw-crest-divider" />

        <div class="tw-transport-cluster">
          <button
            data-df-ui="town"
            class="tw-icon-gem"
            :class="{ active: store.isRunning && !store.replayMode }"
            :title="store.isRunning ? store.copy.v2.pauseSim : store.copy.v2.playSim"
            @click="store.replayMode ? store.exitReplayMode() : store.toggleSimulation()"
          >
            <TownIcon :name="store.isRunning && !store.replayMode ? 'pause' : 'play'" :size="13" />
          </button>

          <button
            data-df-ui="town"
            class="tw-icon-gem tw-speed-gem"
            :class="{ active: store.timeSpeed !== 1 }"
            :title="store.copy.v2.paceHint(store.timeSpeed)"
            @click="cycleSpeed"
          >
            {{ store.timeSpeed }}x
          </button>

          <button
            data-df-ui="town"
            class="tw-icon-gem"
            :disabled="store.tickInFlight"
            :title="store.copy.v2.nextBeat"
            @click="store.triggerTickNow()"
          >
            <TownIcon name="step-forward" :size="13" />
          </button>
        </div>
      </div>

      <!-- Compact live scenario notification pill when paused/replay -->
      <div v-if="store.replayMode" class="tw-replay-pill">
        <span class="tw-replay-dot" />
        <span>{{ store.copy.v2.replayScrubLabel(store.replayIndex + 1, timelineFrames.length) }}</span>
        <button data-df-ui="town" class="tw-replay-exit" @click="store.exitReplayMode()">
          {{ store.copy.v2.liveModeBtn }}
        </button>
      </div>

      <TownHudOnboardingCard />
    </div>
</template>

<style scoped>
.tw-corner-tl {
  position: fixed;
  top: 14px;
  left: 14px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  transform: scale(var(--tw-ui-scale, 1));
  transform-origin: top left;
}

.tw-crest-cluster {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 11px 7px 8px;
  border-radius: 14px;
}

.tw-shield-btn {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  border: 1px solid rgba(212, 166, 86, 0.45);
  background: linear-gradient(180deg, rgba(46, 56, 78, 0.9), rgba(24, 30, 44, 0.95));
  color: #f2cf83;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.tw-shield-btn:hover {
  border-color: #f2cf83;
  background: rgba(64, 78, 108, 0.96);
}

.tw-crest-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.tw-crest-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tw-crest-name {
  font-family: 'Noto Serif SC', 'Georgia', serif;
  font-size: 15px;
  font-weight: 800;
  color: #f7f0df;
  letter-spacing: 0.04em;
}

.tw-act-badge {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 8px;
  border-radius: 99px;
  background: rgba(212, 166, 86, 0.16);
  border: 1px solid rgba(212, 166, 86, 0.42);
  color: #f2cf83;
  white-space: nowrap;
}

.tw-crest-clock-row {
  display: flex;
  align-items: center;
}

.tw-clock-readout {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
  font-weight: 600;
  color: #c7bda7;
}

.tw-crest-divider {
  width: 1px;
  height: 28px;
  background: rgba(212, 166, 86, 0.25);
}

.tw-transport-cluster {
  display: flex;
  align-items: center;
  gap: 5px;
}

.tw-icon-gem {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: 1px solid rgba(212, 166, 86, 0.32);
  background: rgba(26, 33, 49, 0.9);
  color: #e6dcc7;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  font-size: 11px;
  font-weight: 800;
}
.tw-icon-gem:hover:not(:disabled) {
  border-color: #f2cf83;
  color: #fff;
}
.tw-icon-gem.active {
  background: linear-gradient(180deg, #c28e3a, #8d6120);
  border-color: #f6d992;
  color: #fffaf0;
}

.tw-replay-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 10px;
  border-radius: 99px;
  background: rgba(74, 24, 24, 0.92);
  border: 1px solid rgba(248, 113, 113, 0.52);
  color: #fecaca;
  font-size: 11.5px;
  font-weight: 700;
}
.tw-replay-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #f87171;
}
.tw-replay-exit {
  border: none;
  border-radius: 99px;
  padding: 2px 8px;
  background: #ef4444;
  color: #fff;
  font-size: 10.5px;
  font-weight: 800;
  cursor: pointer;
}

/* v4 Doom Clock, Aquarium Badge, Onboarding Card & Theme Controls */
.tw-doom-pill,
.tw-aquarium-pill,
.tw-ending-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 99px;
  font-size: 10.5px;
  font-weight: 800;
  margin-left: 6px;
  cursor: pointer;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-brass-faint);
  color: var(--tw-parchment);
}
.tw-doom-pill.rising {
  border-color: rgba(245, 158, 11, 0.65);
  color: #f59e0b;
}
.tw-doom-pill.critical,
.tw-doom-pill.expired {
  border-color: rgba(224, 90, 90, 0.72);
  background: rgba(224, 90, 90, 0.18);
  color: var(--tw-crimson);
}
.tw-aquarium-pill {
  cursor: default;
  border-color: rgba(52, 211, 153, 0.48);
  color: var(--tw-jade);
}
.tw-ending-pill {
  background: linear-gradient(180deg, #b68436, #8b5e21);
  color: #fffaf0;
}

button {
  pointer-events: auto;
}
.tw-crest-cluster,
.tw-replay-pill {
  pointer-events: auto;
}
</style>

<script setup lang="ts">
import { computed } from 'vue'
import { useTownStore } from '../store'
import { useTownHudScenario } from '../composables/useTownHudScenario'

defineProps<{
  scenarioActionBusy: boolean
}>()

const emit = defineEmits<{
  (e: 'werewolfAction', action: 'next_phase' | 'toggle_hide' | 'reset'): void
  (e: 'battleRoyaleAction', action: 'advance_ring' | 'reset'): void
}>()

const store = useTownStore()
const town = computed(() => store.activeTown)
const wwTargetId = defineModel<string>('wwTargetId', { required: true })
const {
  werewolfState,
  werewolfAliveCount,
  battleRoyaleState,
  brAliveCount,
  councilVoteState,
  relicHuntState,
  isMysteryMode,
  isSliceOfLifeMode,
  activeScenarioHud,
  currentPhaseText,
  unlockedClueCount,
  totalClueCount,
} = useTownHudScenario()

function stepWerewolf(action: 'next_phase' | 'toggle_hide' | 'reset') {
  emit('werewolfAction', action)
}

function stepBattleRoyale(action: 'advance_ring' | 'reset') {
  emit('battleRoyaleAction', action)
}

function toggleWerewolfTarget(npcId: string) {
  wwTargetId.value = wwTargetId.value === npcId ? '' : npcId
}
</script>

<template>
      <!-- Live Werewolf Console (active when scenarioKind === 'werewolf') -->
      <section v-if="werewolfState" class="tw-scenario-live-box">
        <div class="tw-sc-head">
          <strong>{{ store.copy.v4.werewolfTitle }}</strong>
          <span class="tw-sc-pill">
            R{{ werewolfState.round }} · {{ store.copy.v4.werewolfAliveCount(werewolfAliveCount, werewolfState.seats.length) }}
          </span>
        </div>
        <div class="tw-sc-phase">
          {{ store.copy.v4.werewolfPhases[werewolfState.phase] || werewolfState.phase }}
        </div>
        <div v-if="werewolfState.winner" class="tw-sc-winner">
          {{ store.copy.v4.werewolfWinnerBanner(werewolfState.winner) }}
        </div>
        <div class="tw-sc-seat-grid">
          <button
            v-for="seat in werewolfState.seats"
            :key="seat.npcId"
            data-df-ui="town"
            class="tw-sc-seat"
            :class="{ dead: !seat.alive, picked: wwTargetId === seat.npcId }"
            :disabled="!seat.alive"
            @click="toggleWerewolfTarget(seat.npcId)"
          >
            <span class="tw-sc-seat-name">{{ seat.name }}</span>
            <span class="tw-sc-seat-role">
              {{
                !seat.alive
                  ? (seat.eliminatedReason === 'exiled_by_vote' ? store.copy.v4.werewolfExiledTag : store.copy.v4.werewolfFallenTag)
                  : werewolfState.hideRoles
                    ? store.copy.v4.werewolfRoles.hidden
                    : (store.copy.v4.werewolfRoles[seat.role] || seat.role)
              }}
            </span>
          </button>
        </div>
        <div class="tw-sc-actions">
          <button
            data-df-ui="town"
            class="tw-sc-btn primary"
            :disabled="scenarioActionBusy || Boolean(werewolfState.winner)"
            @click="stepWerewolf('next_phase')"
          >
            {{ store.copy.v4.werewolfNextPhaseBtn }}
          </button>
          <button
            data-df-ui="town"
            class="tw-sc-btn"
            :disabled="scenarioActionBusy"
            @click="stepWerewolf('toggle_hide')"
          >
            {{ store.copy.v4.werewolfToggleHideBtn(werewolfState.hideRoles) }}
          </button>
          <button
            data-df-ui="town"
            class="tw-sc-btn"
            :disabled="scenarioActionBusy"
            @click="stepWerewolf('reset')"
          >
            {{ store.copy.v4.werewolfResetBtn }}
          </button>
        </div>
        <div v-if="werewolfState.nightLog.length > 0" class="tw-sc-log">
          <div v-for="(entry, i) in werewolfState.nightLog.slice(0, 4)" :key="i" class="tw-sc-log-row">
            <span>R{{ entry.round }}</span>
            <span>{{ store.copy.v4.werewolfLogLabels[entry.event] || entry.event }}</span>
            <strong v-if="entry.targetName">{{ entry.targetName }}</strong>
          </div>
        </div>
      </section>

      <!-- Live Battle Royale Console (active when scenarioKind === 'battle_royale') -->
      <section v-if="battleRoyaleState" class="tw-scenario-live-box br">
        <div class="tw-sc-head">
          <strong>{{ store.copy.v4.battleRoyaleTitle }}</strong>
          <span class="tw-sc-pill">
            {{ store.copy.v4.battleRoyaleAliveCount(brAliveCount, battleRoyaleState.survivors.length) }}
          </span>
        </div>
        <div class="tw-sc-phase">
          {{ store.copy.v4.battleRoyaleTideLabel(battleRoyaleState.tideRing, battleRoyaleState.maxRings) }}
        </div>
        <div class="tw-tide-bar">
          <div
            class="tw-tide-fill"
            :style="{ width: `${Math.min(100, (battleRoyaleState.tideRing / Math.max(1, battleRoyaleState.maxRings)) * 100)}%` }"
          />
        </div>
        <div v-if="battleRoyaleState.winnerName" class="tw-sc-winner">
          {{ store.copy.v4.battleRoyaleWinnerBanner(battleRoyaleState.winnerName) }}
        </div>
        <div class="tw-sc-seat-grid">
          <button
            v-for="sv in battleRoyaleState.survivors"
            :key="sv.npcId"
            data-df-ui="town"
            class="tw-sc-seat"
            :class="{ dead: !sv.alive }"
            @click="sv.alive && store.inspectNpc(sv.npcId, true)"
          >
            <span class="tw-sc-seat-name">{{ sv.name }}</span>
            <span class="tw-sc-seat-role">HP {{ sv.hp }} · K{{ sv.kills }}</span>
          </button>
        </div>
        <div class="tw-sc-actions">
          <button
            data-df-ui="town"
            class="tw-sc-btn primary"
            :disabled="scenarioActionBusy || Boolean(battleRoyaleState.winnerNpcId)"
            @click="stepBattleRoyale('advance_ring')"
          >
            {{ store.copy.v4.battleRoyaleAdvanceBtn }}
          </button>
          <button
            data-df-ui="town"
            class="tw-sc-btn"
            :disabled="scenarioActionBusy"
            @click="stepBattleRoyale('reset')"
          >
            {{ store.copy.v4.battleRoyaleResetBtn }}
          </button>
        </div>
        <div v-if="battleRoyaleState.combatLog.length > 0" class="tw-sc-log">
          <div v-for="(lg, i) in battleRoyaleState.combatLog.slice(0, 4)" :key="i" class="tw-sc-log-row">
            <span>T{{ lg.ring }}</span>
            <span>{{ store.copy.v4.battleRoyaleLogLabels[lg.event] || lg.event }}</span>
            <strong>{{ lg.actor }}{{ lg.target ? ` -> ${lg.target}` : '' }}</strong>
          </div>
        </div>
      </section>

      <!-- Live Council Vote Console (active when scenarioKind === 'council_vote') -->
      <section v-if="councilVoteState" class="tw-scenario-live-box">
        <div class="tw-sc-head">
          <strong>{{ store.copy.v4.councilTitle }}</strong>
          <span class="tw-sc-pill">R{{ councilVoteState.round }}</span>
        </div>
        <div class="tw-sc-phase">
          {{ store.copy.v4.councilTopics[councilVoteState.topicKey] || councilVoteState.topicKey }} ·
          {{ store.copy.v4.councilPhases[councilVoteState.phase] || councilVoteState.phase }}
        </div>
        <div v-if="councilVoteState.winnerName" class="tw-sc-winner">
          {{ store.copy.v4.councilWinnerBanner(councilVoteState.winnerName) }}
        </div>
        <div class="tw-sc-seat-grid">
          <button
            v-for="cand in councilVoteState.candidates"
            :key="cand.npcId"
            data-df-ui="town"
            class="tw-sc-seat"
            @click="store.inspectNpc(cand.npcId, true)"
          >
            <span class="tw-sc-seat-name">{{ cand.name }}</span>
            <span class="tw-sc-seat-role">{{ cand.roleTitle }}</span>
          </button>
        </div>
        <div class="tw-sc-actions">
          <button
            v-if="councilVoteState.phase !== 'verdict'"
            data-df-ui="town"
            class="tw-sc-btn primary"
            @click="store.runCouncilAction({ action: 'next_phase' })"
          >
            {{ store.copy.v4.councilNextPhaseBtn }}
          </button>
          <button
            v-else
            data-df-ui="town"
            class="tw-sc-btn primary"
            @click="store.runCouncilAction({ action: 'reset' })"
          >
            {{ store.copy.v4.councilResetBtn }}
          </button>
        </div>
        <div v-if="councilVoteState.ballots.length > 0" class="tw-sc-log">
          <div v-for="b in councilVoteState.ballots.slice(0, 4)" :key="b.voterId" class="tw-sc-log-row">
            <strong>{{ b.voterName }}</strong>
            <span>-> {{ b.candidateName }}</span>
          </div>
        </div>
      </section>

      <!-- Live Unique Relic Hunt Console (active when scenarioKind === 'relic_hunt') -->
      <section v-if="relicHuntState" class="tw-scenario-live-box">
        <div class="tw-sc-head">
          <strong>{{ store.copy.v4.relicTitle }}</strong>
          <span class="tw-sc-pill">
            {{ store.copy.v4.relicNames[relicHuntState.relicKey] || relicHuntState.relicKey }}
          </span>
        </div>
        <div class="tw-sc-phase">
          {{ store.copy.v4.relicHolderLabel }}: {{ relicHuntState.holderName }}
        </div>
        <div v-if="relicHuntState.holderType === 'player'" class="tw-sc-winner">
          {{ store.copy.v4.relicOwnedBadge }}
        </div>
        <div v-else class="tw-sc-actions">
          <button
            data-df-ui="town"
            class="tw-sc-btn primary"
            @click="store.runRelicAction({ action: 'trade', targetNpcId: relicHuntState.holderId })"
          >
            {{ store.copy.v4.relicTradeBtn }}
          </button>
          <button
            data-df-ui="town"
            class="tw-sc-btn"
            @click="store.runRelicAction({ action: 'steal', targetNpcId: relicHuntState.holderId })"
          >
            {{ store.copy.v4.relicStealBtn }}
          </button>
          <button
            data-df-ui="town"
            class="tw-sc-btn"
            @click="store.runRelicAction({ action: 'ally', targetNpcId: relicHuntState.holderId })"
          >
            {{ store.copy.v4.relicAllyBtn }}
          </button>
        </div>
      </section>

      <!-- Live Mystery Investigation Console (active when scenarioKind === 'mystery') -->
      <section v-if="isMysteryMode" class="tw-scenario-live-box">
        <div class="tw-sc-head">
          <strong>{{ town?.scenario?.title || store.copy.v4.scenarioKinds.mystery.title }}</strong>
          <span class="tw-sc-pill">{{ unlockedClueCount }}/{{ totalClueCount }}</span>
        </div>
        <div class="tw-sc-phase">{{ currentPhaseText }}</div>
        <div class="tw-sc-actions">
          <button data-df-ui="town" class="tw-sc-btn primary" @click="store.openDiceCheck()">
            {{ store.copy.v4.hotbarDice }}
          </button>
          <button data-df-ui="town" class="tw-sc-btn" @click="store.worldIntroOpen = true">
            {{ store.copy.v2.hotbarClues }}
          </button>
        </div>
      </section>

      <!-- Cozy Slice-of-Life Overview Card (active when scenarioKind === 'slice_of_life') -->
      <section v-else-if="isSliceOfLifeMode" class="tw-scenario-live-box">
        <div class="tw-sc-head">
          <strong>{{ town?.scenario?.title || store.copy.v4.scenarioKinds.slice_of_life.title }}</strong>
          <span class="tw-sc-pill">
            {{ activeScenarioHud.cozyResidentsCount ? activeScenarioHud.cozyResidentsCount((town?.npcs.length ?? 0)) : (town?.npcs.length ?? 0) }}
          </span>
        </div>
        <div class="tw-sc-phase">
          {{ currentPhaseText || activeScenarioHud.cozyStatusLabel }}
        </div>
        <div class="tw-sc-actions">
          <button data-df-ui="town" class="tw-sc-btn primary" @click="store.worldForgeOpen = true">
            {{ store.copy.v4.hotbarForge }}
          </button>
          <button data-df-ui="town" class="tw-sc-btn" @click="store.worldIntroOpen = true">
            {{ activeScenarioHud.chronicleLabel }}
          </button>
        </div>
      </section>
</template>

<style scoped>
.tw-scenario-live-box {
  padding: 10px;
  border-bottom: 1px solid var(--tw-brass-dim);
  background: var(--tw-obsidian-soft);
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.tw-scenario-live-box.br {
  background: var(--tw-obsidian-soft);
}

.tw-sc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 12px;
  color: var(--tw-brass-bright);
}

.tw-sc-pill {
  font-size: 10px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
}

.tw-sc-phase {
  font-size: 11px;
  font-weight: 700;
  color: var(--tw-parchment);
}

.tw-tide-bar {
  height: 6px;
  border-radius: 99px;
  background: var(--tw-input-bg);
  overflow: hidden;
  border: 1px solid rgba(14, 165, 233, 0.45);
}

.tw-tide-fill {
  height: 100%;
  background: linear-gradient(90deg, #0ea5e9, #f97316);
  transition: width 0.25s ease;
}

.tw-sc-winner {
  padding: 5px 8px;
  border-radius: 8px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass);
  color: var(--tw-brass-bright);
  font-size: 11px;
  font-weight: 800;
}

.tw-sc-seat-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px;
}

.tw-sc-seat {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  padding: 4px 7px;
  border-radius: 7px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  font-size: 10.5px;
  cursor: pointer;
  text-align: left;
}

.tw-sc-seat.picked {
  border-color: var(--tw-brass);
  background: var(--tw-brass-faint);
}

.tw-sc-seat.dead {
  opacity: 0.48;
  text-decoration: line-through;
  cursor: default;
}

.tw-sc-seat-name {
  font-weight: 700;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tw-sc-seat-role {
  font-size: 9.5px;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
}

.tw-sc-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.tw-sc-btn {
  border: 1px solid var(--tw-brass-dim);
  background: linear-gradient(180deg, var(--tw-btn-top), var(--tw-btn-bottom));
  color: var(--tw-parchment);
  font-size: 11px;
  font-weight: 700;
  border-radius: 8px;
  padding: 4px 8px;
  cursor: pointer;
}

.tw-sc-btn.primary {
  background: linear-gradient(180deg, #d99b38, #9c6b20);
  border-color: #f6d992;
  color: #fffaf0;
}

.tw-sc-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.tw-sc-log {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding-top: 4px;
  border-top: 1px dashed var(--tw-brass-dim);
}

.tw-sc-log-row {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 10.5px;
  color: var(--tw-parchment-muted);
}

.tw-sc-log-row strong {
  color: var(--tw-brass-bright);
}

button {
  pointer-events: auto;
}
</style>

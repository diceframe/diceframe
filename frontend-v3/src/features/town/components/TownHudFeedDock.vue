<script setup lang="ts">
import { useTownStore } from '../store'
import { useTownHudFeed, type TrpgFeedTab } from '../composables/useTownHudFeed'
import { useTownHudScenario } from '../composables/useTownHudScenario'
import { useTownHudScenarioActions } from '../composables/useTownHudScenarioActions'
import TownIcon from './TownIcon.vue'
import TownHudScenarioConsoles from './TownHudScenarioConsoles.vue'

const store = useTownStore()
const trpgFeedOpen = defineModel<boolean>('trpgFeedOpen', { default: false })
const { activeScenarioHud } = useTownHudScenario()
const { trpgFeedTab, trpgFeedGrouped } = useTownHudFeed()
const { scenarioActionBusy, wwTargetId, stepWerewolf, stepBattleRoyale } =
  useTownHudScenarioActions()

function closeFeed() {
  trpgFeedOpen.value = false
}

function setFeedTab(tab: TrpgFeedTab) {
  trpgFeedTab.value = tab
}

function updateWerewolfTarget(value: string) {
  wwTargetId.value = value
}
</script>

<template>
    <aside v-if="trpgFeedOpen" class="tw-trpg-feed-dock tw-glass-dark">
      <div class="tw-feed-head">
        <strong>{{ activeScenarioHud.feedTitle }}</strong>
        <button data-df-ui="town" class="tw-feed-close" @click="closeFeed">
          <TownIcon name="close" :size="13" />
        </button>
      </div>

      <TownHudScenarioConsoles
        :ww-target-id="wwTargetId"
        @update:ww-target-id="updateWerewolfTarget"
        :scenario-action-busy="scenarioActionBusy"
        @werewolf-action="stepWerewolf"
        @battle-royale-action="stepBattleRoyale"
      />
      <div class="tw-feed-pace-bar" :class="{ paused: !store.isRunning }" @click="store.toggleSimulation()">
        <span class="tw-pace-dot" :class="{ live: store.isRunning && !store.replayMode }" />
        <span>
          {{
            store.isRunning && !store.replayMode
              ? store.copy.v4.autoPaceRunning(store.timeSpeed === 0 ? 1 : store.timeSpeed)
              : store.copy.v4.autoPacePaused
          }}
        </span>
      </div>

      <div class="tw-feed-tabs">
        <button
          data-df-ui="town"
          class="tw-feed-tab"
          :class="{ active: trpgFeedTab === 'all' }"
          @click="setFeedTab('all')"
        >
          {{ activeScenarioHud.tabAll }}
        </button>
        <button
          data-df-ui="town"
          class="tw-feed-tab"
          :class="{ active: trpgFeedTab === 'drama' }"
          @click="setFeedTab('drama')"
        >
          {{ activeScenarioHud.tabDrama }}
        </button>
        <button
          data-df-ui="town"
          class="tw-feed-tab"
          :class="{ active: trpgFeedTab === 'checks' }"
          @click="setFeedTab('checks')"
        >
          {{ activeScenarioHud.tabChecks }}
        </button>
      </div>
      <div class="tw-feed-scroll">
        <div v-if="trpgFeedGrouped.length === 0" class="tw-feed-empty">
          {{ activeScenarioHud.emptyHint }}
        </div>
        <template v-for="row in trpgFeedGrouped" :key="row.item.id">
          <div v-if="row.showDayHeader" class="tw-feed-day-sep">
            <span>{{ store.copy.v4.feedDayDivider(row.item.day) }}</span>
          </div>
          <article
            class="tw-feed-card"
            :class="{ clickable: Boolean(row.item.speakerId) }"
            @click="row.item.speakerId && store.inspectNpc(row.item.speakerId, true)"
          >
            <div v-if="row.item.beatText" class="tw-feed-beat-banner">
              {{ row.item.beatText }}
            </div>
            <div class="tw-feed-card-top">
              <span class="tw-feed-speaker">{{ row.item.speakerName }}</span>
              <span v-if="row.item.partnerName" class="tw-feed-partner">→ {{ row.item.partnerName }}</span>
              <span v-if="row.item.causeLabel" class="tw-feed-cause">{{ row.item.causeLabel }}</span>
              <span v-if="row.item.badgeText" class="tw-feed-badge" :class="row.item.badgeTone">{{ row.item.badgeText }}</span>
              <span class="tw-feed-meta">{{ row.item.timeLabel }}{{ row.item.locationLabel ? ` · ${row.item.locationLabel}` : '' }}</span>
            </div>
            <template v-if="row.item.turns && row.item.turns.length > 0">
              <div v-for="turn in row.item.turns" :key="turn.id" class="tw-feed-turn-line">
                <p class="tw-feed-speech">
                  <strong class="tw-feed-turn-who">{{ turn.speakerName }}: </strong>{{ turn.speechText }}
                </p>
                <p v-if="turn.thoughtText" class="tw-feed-thought">{{ turn.thoughtText }}</p>
              </div>
            </template>
            <template v-else>
              <p class="tw-feed-speech">{{ row.item.speechText }}</p>
              <p v-if="row.item.thoughtText" class="tw-feed-thought">{{ row.item.thoughtText }}</p>
            </template>
            <p v-if="row.item.effectText" class="tw-feed-effect">{{ row.item.effectText }}</p>
            <p v-else-if="row.item.actionText" class="tw-feed-action">{{ row.item.actionText }}</p>
          </article>
        </template>
      </div>
    </aside>
</template>

<style scoped>
/* ===== DOCKED LIVE TRPG THEATER FEED ===== */
.tw-trpg-feed-dock {
  position: fixed;
  top: 64px;
  right: 14px;
  bottom: 94px;
  width: 332px;
  border-radius: 14px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  z-index: 34;
}

.tw-feed-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px 8px;
  border-bottom: 1px solid var(--tw-brass-dim);
  color: var(--tw-parchment);
  font-size: 13px;
}

.tw-feed-close {
  border: none;
  background: transparent;
  color: var(--tw-parchment-muted);
  cursor: pointer;
  padding: 2px;
}

.tw-feed-tabs {
  display: flex;
  gap: 6px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--tw-brass-dim);
}

.tw-feed-tab {
  flex: 1;
  border: 1px solid var(--tw-brass-dim);
  background: linear-gradient(180deg, var(--tw-btn-top), var(--tw-btn-bottom));
  color: var(--tw-parchment-muted);
  font-size: 11px;
  font-weight: 700;
  padding: 5px 6px;
  border-radius: 8px;
  cursor: pointer;
}

.tw-feed-tab.active {
  background: var(--tw-brass-faint);
  border-color: var(--tw-brass);
  color: var(--tw-parchment);
  font-weight: 800;
}

.tw-feed-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tw-feed-empty {
  color: var(--tw-parchment-dim);
  font-size: 12px;
  text-align: center;
  padding: 24px 12px;
}

.tw-feed-card {
  padding: 9px 10px;
  border-radius: 10px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.tw-feed-card.clickable {
  cursor: pointer;
}

.tw-feed-card.clickable:hover {
  border-color: var(--tw-brass);
}

.tw-feed-card-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  font-size: 11px;
}

.tw-feed-speaker {
  font-weight: 800;
  color: var(--tw-brass-bright);
}

.tw-feed-partner {
  color: var(--tw-parchment-muted);
}

.tw-feed-meta {
  margin-left: auto;
  color: var(--tw-parchment-dim);
  font-size: 10px;
}

.tw-feed-badge {
  padding: 1px 6px;
  border-radius: 99px;
  font-size: 10px;
  font-weight: 700;
}

.tw-feed-badge.good {
  background: rgba(18, 120, 84, 0.16);
  color: var(--tw-jade);
}

.tw-feed-badge.bad {
  background: rgba(184, 41, 41, 0.16);
  color: var(--tw-crimson);
}

.tw-feed-action {
  margin: 0;
  font-size: 11px;
  color: var(--tw-parchment-muted);
  font-style: italic;
}

.tw-feed-speech {
  margin: 0;
  font-size: 12px;
  line-height: 1.48;
  color: var(--tw-parchment);
}

.tw-feed-thought {
  margin: 2px 0 0;
  padding: 4px 7px;
  border-radius: 6px;
  background: var(--tw-brass-faint);
  font-size: 11px;
  line-height: 1.4;
  color: var(--tw-bubble-mind-text);
  font-style: italic;
}

.tw-feed-pace-bar {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 12px;
  font-size: 11px;
  color: var(--tw-parchment-muted);
  background: rgba(18, 120, 84, 0.12);
  border-bottom: 1px solid var(--tw-brass-dim);
  cursor: pointer;
}

.tw-feed-pace-bar.paused {
  background: rgba(184, 134, 58, 0.12);
}

.tw-pace-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--tw-parchment-dim);
  flex-shrink: 0;
}

.tw-pace-dot.live {
  background: var(--tw-jade);
  box-shadow: 0 0 6px var(--tw-jade);
}

.tw-feed-day-sep {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 4px 0 2px;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.06em;
  color: var(--tw-brass-bright);
}

.tw-feed-day-sep::before,
.tw-feed-day-sep::after {
  content: '';
  flex: 1;
  height: 1px;
  background: var(--tw-brass-dim);
}

.tw-feed-beat-banner {
  padding: 4px 8px;
  border-radius: 6px;
  background: rgba(212, 166, 86, 0.18);
  border: 1px solid rgba(212, 166, 86, 0.42);
  color: var(--tw-brass-bright);
  font-size: 11px;
  font-weight: 700;
}

.tw-feed-cause {
  padding: 1px 6px;
  border-radius: 99px;
  background: rgba(148, 163, 184, 0.15);
  color: var(--tw-parchment-muted);
  font-size: 10px;
  font-weight: 600;
}

.tw-feed-turn-line {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-top: 3px;
}

.tw-feed-turn-who {
  color: var(--tw-brass-bright);
  font-weight: 700;
}

.tw-feed-effect {
  margin: 3px 0 0;
  padding: 4px 8px;
  border-radius: 6px;
  background: rgba(18, 120, 84, 0.16);
  border-left: 2px solid var(--tw-jade);
  color: var(--tw-jade);
  font-size: 11px;
  font-weight: 700;
}

button {
  pointer-events: auto;
}
.tw-trpg-feed-dock {
  pointer-events: auto;
}
</style>

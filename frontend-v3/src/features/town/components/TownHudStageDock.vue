<script setup lang="ts">
import { computed } from 'vue'
import { useTownStore } from '../store'
import { formatTownLocation } from '../composables/townHudHelpers'
import TownIcon from './TownIcon.vue'
import TownHudAvatarTray from './TownHudAvatarTray.vue'
import TownHudChronicleRail from './TownHudChronicleRail.vue'

defineProps<{
  shifted: boolean
}>()

const store = useTownStore()
const stageMinimized = defineModel<boolean>('stageMinimized', { default: false })

const timelineFrames = computed(() => store.activeTown?.timelineHistory ?? [])

const speakerNpc = computed(() => {
  const t = store.activeStageTurn
  if (!t || !store.activeTown) return null
  return store.activeTown.npcs.find((n) => n.id === t.speakerId) ?? null
})

const listenerNpc = computed(() => {
  const t = store.activeStageTurn
  if (!t?.listenerId || !store.activeTown) return null
  return store.activeTown.npcs.find((n) => n.id === t.listenerId) ?? null
})

function formatLocation(locId: string): string {
  return formatTownLocation(store.activeTown, locId, store.copy.v2.regionNames)
}

function restoreStage() {
  stageMinimized.value = false
}

function minimizeStage() {
  stageMinimized.value = true
}
</script>

<template>
    <div v-if="store.activeTown" class="tw-stage-dock" :class="{ shifted }">
      <TownHudAvatarTray v-if="store.avatarMode" />

      <!-- Minimized Subtitle Chip when player hides dialogue stage -->
      <button
        v-if="stageMinimized"
        data-df-ui="town"
        class="tw-stage-restore tw-glass-dark"
        @click="restoreStage"
      >
        <TownIcon name="message" :size="14" />
        <span class="tw-restore-line">
          <strong v-if="store.activeStageTurn">{{ store.activeStageTurn.speakerName }}:</strong>
          {{ store.activeStageTurn?.speech || store.copy.v2.stageListening }}
        </span>
        <span class="tw-restore-chip">{{ store.copy.v2.expandStageBtn }}</span>
      </button>

      <!-- Full JRPG Portrait Dialogue Box -->
      <div v-else class="tw-jrpg-stage tw-rpg-panel">
        <!-- Protruding Speaker Bust Portrait -->
        <div
          v-if="speakerNpc?.avatarUrl"
          class="tw-portrait-bezel speaker"
          @click="store.inspectNpc(speakerNpc.id, true)"
        >
          <img :src="speakerNpc.avatarUrl" :alt="speakerNpc.name" />
        </div>

        <div class="tw-jrpg-body">
          <!-- Nameplate & Meta Ribbon -->
          <div class="tw-jrpg-header">
            <div class="tw-jrpg-speaker">
              <strong v-if="store.activeStageTurn">{{ store.activeStageTurn.speakerName }}</strong>
              <strong v-else>{{ store.activeTown.name }}</strong>
              <span v-if="store.activeStageTurn?.roleTitle" class="tw-role-tag">
                {{ store.activeStageTurn.roleTitle }}
              </span>
              <span v-if="listenerNpc" class="tw-listener-chip" @click="store.inspectNpc(listenerNpc.id, true)">
                <img v-if="listenerNpc.avatarUrl" :src="listenerNpc.avatarUrl" :alt="listenerNpc.name" />
                <span>{{ store.copy.v2.talkingToLabel(listenerNpc.name) }}</span>
              </span>
            </div>

            <div class="tw-jrpg-meta">
              <span v-if="store.activeStageTurn" class="tw-loc-stamp">
                {{ formatLocation(store.activeStageTurn.locationId) }} · {{ store.activeStageTurn.timeText }}
              </span>
              <button
                data-df-ui="town"
                class="tw-stage-min-btn"
                :title="store.copy.v2.minimizeStageBtn"
                @click="minimizeStage"
              >
                <TownIcon name="chevron-down" :size="14" />
              </button>
            </div>
          </div>

          <!-- Stage Action Cue -->
          <p v-if="store.activeStageTurn?.action" class="tw-stage-action">
            {{ store.activeStageTurn.action }}
          </p>

          <!-- Main Spoken Line -->
          <p v-if="store.activeStageTurn" class="tw-jrpg-speech">
            “{{ store.activeStageTurn.speech }}”
          </p>
          <p v-else class="tw-jrpg-speech muted">
            {{ store.copy.v2.stageListening }}
          </p>

          <!-- Warm Amber Inner Monologue Strip (lives cleanly inside dialogue stage, NEVER overlaps on map!) -->
          <div v-if="store.activeStageTurn?.innerThought" class="tw-jrpg-mind">
            <span class="tw-mind-tag">{{ store.copy.v2.mindBadge }}</span>
            <span class="tw-mind-copy">{{ store.activeStageTurn.innerThought }}</span>
          </div>

          <TownHudChronicleRail v-if="timelineFrames.length > 0" />
        </div>
      </div>
    </div>
</template>

<style scoped>
.tw-stage-dock {
  position: fixed;
  bottom: 14px;
  left: calc(50% + 90px);
  transform: translateX(-50%) scale(var(--tw-ui-scale, 1));
  transform-origin: bottom center;
  width: min(650px, calc(100vw - 280px));
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 8px;
  transition: left 0.22s ease, width 0.22s ease;
}
.tw-stage-dock.shifted {
  left: calc(50% - 70px);
  width: min(580px, calc(100vw - 610px));
}

.tw-stage-restore {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 14px;
  border-radius: 12px;
  color: #f5efe0;
  font-size: 13px;
  cursor: pointer;
  text-align: left;
}
.tw-restore-line {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tw-restore-chip {
  font-size: 11px;
  font-weight: 700;
  color: #f2cf83;
  flex-shrink: 0;
}

.tw-jrpg-stage {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 13px 16px 10px;
  border-radius: 16px;
  border: 1.5px solid rgba(212, 166, 86, 0.5);
  box-shadow:
    0 18px 44px rgba(4, 7, 14, 0.68),
    inset 0 1px 0 rgba(242, 207, 131, 0.24);
}

.tw-portrait-bezel {
  width: 82px;
  height: 82px;
  border-radius: 14px;
  overflow: hidden;
  border: 2px solid #d4a656;
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.55), 0 0 0 3px rgba(212, 166, 86, 0.16);
  background: #141a27;
  flex-shrink: 0;
  cursor: pointer;
  margin-top: -22px;
}
.tw-portrait-bezel img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.tw-jrpg-body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.tw-jrpg-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.tw-jrpg-speaker {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  min-width: 0;
}

.tw-jrpg-speaker strong {
  font-family: 'Noto Serif SC', 'Georgia', serif;
  font-size: 15.5px;
  color: #f7e6bf;
  letter-spacing: 0.03em;
}

.tw-role-tag {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 7px;
  border-radius: 6px;
  background: rgba(212, 166, 86, 0.16);
  border: 1px solid rgba(212, 166, 86, 0.34);
  color: #e6c687;
}

.tw-listener-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 1px 7px 1px 2px;
  border-radius: 99px;
  background: rgba(30, 41, 59, 0.72);
  border: 1px solid rgba(148, 163, 184, 0.25);
  color: #cbd5e1;
  font-size: 11px;
  cursor: pointer;
}
.tw-listener-chip img {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  object-fit: cover;
}

.tw-jrpg-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.tw-loc-stamp {
  font-size: 11px;
  color: var(--tw-parchment-dim);
  white-space: nowrap;
}

.tw-stage-min-btn {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-btn-top);
  color: var(--tw-parchment-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.tw-stage-min-btn:hover {
  border-color: var(--tw-brass);
  color: var(--tw-parchment);
}

.tw-stage-action {
  margin: 0;
  font-size: 11.5px;
  font-style: italic;
  color: var(--tw-parchment-muted);
}

.tw-jrpg-speech {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.56;
  color: var(--tw-parchment);
  font-weight: 500;
}
.tw-jrpg-speech.muted {
  color: var(--tw-parchment-dim);
  font-size: 13px;
}

.tw-jrpg-mind {
  display: flex;
  align-items: baseline;
  gap: 7px;
  padding: 5px 9px;
  border-radius: 8px;
  background: var(--tw-brass-faint);
  border-left: 2.5px solid var(--tw-brass);
  font-size: 12px;
  line-height: 1.45;
  color: var(--tw-bubble-mind-text);
}

.tw-mind-tag {
  font-size: 10px;
  font-weight: 800;
  color: var(--tw-brass-bright);
  letter-spacing: 0.04em;
  flex-shrink: 0;
}

.tw-mind-copy {
  font-style: italic;
}

button,
input {
  pointer-events: auto;
}
.tw-jrpg-stage,
.tw-stage-restore {
  pointer-events: auto;
}
</style>

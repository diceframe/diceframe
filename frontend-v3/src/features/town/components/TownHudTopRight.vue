<script setup lang="ts">
import { computed } from 'vue'
import { useTownStore } from '../store'
import { useTownHudScenario } from '../composables/useTownHudScenario'
import TownIcon from './TownIcon.vue'

const store = useTownStore()
const displayPopoverOpen = defineModel<boolean>('displayPopoverOpen', { default: false })
const trpgFeedOpen = defineModel<boolean>('trpgFeedOpen', { default: false })
const { activeScenarioHud } = useTownHudScenario()

const uiScalePct = computed(() => Math.round(store.uiScale * 100))

function onUiScaleInput(e: Event) {
  const val = Number((e.target as HTMLInputElement).value)
  store.setUiScale(val / 100)
}

function toggleDisplayPopover() {
  displayPopoverOpen.value = !displayPopoverOpen.value
  if (displayPopoverOpen.value) {
    store.sidePanelCollapsed = true
  }
}

function toggleCodexPanel() {
  store.sidePanelCollapsed = !store.sidePanelCollapsed
  if (!store.sidePanelCollapsed) {
    displayPopoverOpen.value = false
    trpgFeedOpen.value = false
  }
}

function toggleTrpgFeed() {
  trpgFeedOpen.value = !trpgFeedOpen.value
  if (trpgFeedOpen.value) {
    store.sidePanelCollapsed = true
    displayPopoverOpen.value = false
  }
}

function openAiSetupFromPopover() {
  displayPopoverOpen.value = false
  store.aiSetupOpen = true
}
</script>

<template>
    <div v-if="store.activeTown" class="tw-corner-tr" :class="{ shifted: trpgFeedOpen || !store.sidePanelCollapsed }">
      <div class="tw-util-ribbon tw-glass-dark">
        <button
          data-df-ui="town"
          class="tw-util-btn"
          title="-"
          @click="store.requestCamera('zoom_out')"
        >
          <TownIcon name="zoom-out" :size="14" />
        </button>
        <button
          data-df-ui="town"
          class="tw-util-btn"
          title="+"
          @click="store.requestCamera('zoom_in')"
        >
          <TownIcon name="zoom-in" :size="14" />
        </button>
        <button
          data-df-ui="town"
          class="tw-util-btn"
          :title="store.copy.v2.zoomReset"
          @click="store.requestCamera('reset')"
        >
          <TownIcon name="compass" :size="14" />
        </button>
        <button
          data-df-ui="town"
          class="tw-util-btn"
          :class="{ active: displayPopoverOpen }"
          :title="store.copy.v2.displaySettingsBtn"
          @click="toggleDisplayPopover"
        >
          <TownIcon name="menu" :size="14" />
        </button>
        <div class="tw-util-sep" />
        <button
          data-df-ui="town"
          class="tw-util-text-btn"
          :class="{ active: trpgFeedOpen }"
          @click="toggleTrpgFeed"
        >
          <TownIcon name="book" :size="13" />
          <span>{{ activeScenarioHud.feedBtn }}</span>
        </button>
        <div class="tw-util-sep" />
        <button
          data-df-ui="town"
          class="tw-util-text-btn tw-codex-trigger"
          :class="{ active: !store.sidePanelCollapsed }"
          @click="toggleCodexPanel"
        >
          <TownIcon name="users" :size="13" />
          <span>{{ store.copy.v2.codexTabCast }} ({{ store.activeTown.npcs.length }})</span>
        </button>
      </div>

      <!-- Display / Theme / Audio / AI Setup Popover -->
      <div v-if="displayPopoverOpen" class="tw-scale-popover tw-glass-dark">
        <div class="tw-scale-head">
          <span>{{ store.copy.v4.themeLabel }}</span>
        </div>
        <div class="tw-theme-toggle-row">
          <button
            data-df-ui="town"
            class="tw-scale-chip"
            :class="{ active: store.uiTheme === 'obsidian' }"
            @click="store.setUiTheme('obsidian')"
          >
            {{ store.copy.v4.themeObsidian }}
          </button>
          <button
            data-df-ui="town"
            class="tw-scale-chip"
            :class="{ active: store.uiTheme === 'parchment' }"
            @click="store.setUiTheme('parchment')"
          >
            {{ store.copy.v4.themeParchment }}
          </button>
        </div>

        <div class="tw-scale-head">
          <span>{{ store.copy.v4.soundLabel }}</span>
          <button
            data-df-ui="town"
            class="tw-scale-chip"
            :class="{ active: store.soundEnabled }"
            @click="store.setSoundEnabled(!store.soundEnabled)"
          >
            {{ store.soundEnabled ? store.copy.v4.soundOn : store.copy.v4.soundOff }}
          </button>
        </div>

        <div class="tw-scale-head">
          <span>{{ store.copy.v2.uiScaleLabel }}</span>
          <strong>{{ uiScalePct }}%</strong>
        </div>
        <input
          type="range"
          min="75"
          max="135"
          step="5"
          :value="uiScalePct"
          class="tw-rail-slider"
          @input="onUiScaleInput"
        />
        <div class="tw-scale-presets">
          <button data-df-ui="town" class="tw-scale-chip" :class="{ active: uiScalePct === 85 }" @click="store.setUiScale(0.85)">
            85%
          </button>
          <button data-df-ui="town" class="tw-scale-chip" :class="{ active: uiScalePct === 100 }" @click="store.setUiScale(1)">
            100%
          </button>
          <button data-df-ui="town" class="tw-scale-chip" :class="{ active: uiScalePct === 115 }" @click="store.setUiScale(1.15)">
            115%
          </button>
          <button data-df-ui="town" class="tw-scale-chip" :class="{ active: uiScalePct === 130 }" @click="store.setUiScale(1.3)">
            130%
          </button>
        </div>

        <div v-if="!store.activeShareCode" class="tw-popover-share">
          <div class="tw-scale-head">
            <span>{{ store.copy.shareTitle }}</span>
            <code v-if="store.activeTown.shareCode" class="tw-share-code-pill">
              {{ store.activeTown.id }}:{{ store.activeTown.shareCode }}
            </code>
          </div>
          <div class="tw-popover-share-row">
            <button
              v-if="!store.activeTown.shareCode"
              data-df-ui="town"
              class="town-btn town-btn-green town-btn-sm tw-share-full"
              @click="store.updateShareStatus(false)"
            >
              <TownIcon name="share" :size="13" />
              <span>{{ store.copy.shareEnableBtn }}</span>
            </button>
            <template v-else>
              <button
                data-df-ui="town"
                class="town-btn town-btn-green town-btn-sm tw-share-grow"
                @click="store.copyShareLink()"
              >
                <TownIcon name="share" :size="13" />
                <span>{{ store.copy.shareCopyBtn }}</span>
              </button>
              <button
                data-df-ui="town"
                class="town-btn town-btn-danger town-btn-sm"
                @click="store.updateShareStatus(true)"
              >
                {{ store.copy.shareDisableBtn }}
              </button>
            </template>
          </div>
        </div>

        <button
          data-df-ui="town"
          class="town-btn town-btn-indigo town-btn-sm tw-popover-ai-btn"
          @click="openAiSetupFromPopover"
        >
          <TownIcon name="sparkles" :size="13" />
          <span>{{ store.copy.v4.aiSetupBtn }}</span>
        </button>
      </div>
    </div>
</template>

<style scoped>
.tw-corner-tr {
  position: fixed;
  top: 14px;
  right: 14px;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 8px;
  transition: right 0.22s ease;
  transform: scale(var(--tw-ui-scale, 1));
  transform-origin: top right;
}
.tw-corner-tr.shifted {
  right: 358px;
}

.tw-scale-popover {
  pointer-events: auto;
  width: 210px;
  padding: 11px 12px;
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tw-scale-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: #dcd3bf;
}
.tw-scale-head strong {
  color: #f2cf83;
}
.tw-scale-presets {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 4px;
}
.tw-scale-chip {
  padding: 3px 4px;
  border-radius: 6px;
  border: 1px solid rgba(212, 166, 86, 0.24);
  background: rgba(20, 26, 39, 0.86);
  color: #c7bda7;
  font-size: 10.5px;
  font-weight: 700;
  cursor: pointer;
}
.tw-scale-chip.active,
.tw-scale-chip:hover {
  border-color: #f2cf83;
  background: rgba(212, 166, 86, 0.22);
  color: #fef3c7;
}

.tw-util-ribbon {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 5px 7px;
  border-radius: 12px;
}

.tw-util-btn {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: #dcd3bf;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.tw-util-btn:hover {
  background: rgba(212, 166, 86, 0.14);
  border-color: rgba(212, 166, 86, 0.36);
  color: #f2cf83;
}

.tw-util-sep {
  width: 1px;
  height: 20px;
  background: rgba(212, 166, 86, 0.24);
  margin: 0 3px;
}

.tw-util-text-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 30px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid rgba(212, 166, 86, 0.28);
  background: rgba(28, 36, 52, 0.86);
  color: #f0e6d2;
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}
.tw-util-text-btn:hover {
  border-color: #f2cf83;
  color: #fff;
}
.tw-codex-trigger.active {
  background: linear-gradient(180deg, #b68436, #875b1e);
  border-color: #f5d88f;
  color: #fff;
}

.tw-theme-toggle-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
  margin-bottom: 6px;
}
.tw-popover-share {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 8px;
  margin-top: 6px;
  border-top: 1px solid var(--tw-brass-dim);
}

.tw-share-code-pill {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 6px;
  background: var(--tw-brass-faint);
  color: var(--tw-brass-bright);
  border: 1px solid var(--tw-brass-dim);
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tw-popover-share-row {
  display: flex;
  gap: 6px;
  align-items: center;
}

.tw-share-full {
  width: 100%;
}

.tw-share-grow {
  flex: 1;
}

.tw-popover-ai-btn {
  width: 100%;
  margin-top: 6px;
}

.tw-rail-slider {
  flex: 1;
  accent-color: #d4a656;
  height: 4px;
  cursor: pointer;
}

button,
input {
  pointer-events: auto;
}
.tw-util-ribbon {
  pointer-events: auto;
}
</style>

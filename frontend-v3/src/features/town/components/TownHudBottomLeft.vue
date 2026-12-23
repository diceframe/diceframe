<script setup lang="ts">
import { computed } from 'vue'
import { useTownStore } from '../store'
import { minimapBackgroundUrl } from '../composables/townHudHelpers'
import { useTownHudScenario } from '../composables/useTownHudScenario'
import TownIcon from './TownIcon.vue'

const store = useTownStore()
const {
  activeScenarioHud,
  isMysteryMode,
  unlockedClueCount,
  totalClueCount,
} = useTownHudScenario()

const minimapBgUrl = computed(() =>
  minimapBackgroundUrl(store.activeTown, store.hd2dMinimapUrl),
)

function onMinimapClick(e: MouseEvent) {
  const el = e.currentTarget as HTMLElement | null
  if (!el) return
  const rect = el.getBoundingClientRect()
  const nx = (e.clientX - rect.left) / Math.max(1, rect.width)
  const ny = (e.clientY - rect.top) / Math.max(1, rect.height)
  store.panCameraToNorm(nx, ny)
}
</script>

<template>
    <div class="tw-corner-bl">
      <!-- 6-Slot RPG Hotbar above minimap (2x3 grid, crisp short labels, zero truncation) -->
      <div class="tw-hotbar">
        <button
          data-df-ui="town"
          class="tw-hot-slot"
          :class="{ active: store.avatarMode }"
          :title="store.avatarMode ? store.copy.v2.exitAvatarBtn : store.copy.v2.enterAvatarBtn"
          @click="store.toggleAvatarMode()"
        >
          <span class="tw-hotkey">1</span>
          <TownIcon name="users" :size="14" />
          <span class="tw-hot-label">
            {{ store.avatarMode ? store.copy.v2.hotbarExitAvatar : store.copy.v2.hotbarAvatar }}
          </span>
        </button>

        <button
          data-df-ui="town"
          class="tw-hot-slot brass"
          :title="store.copy.v4.diceModalTitle"
          @click="store.openDiceCheck()"
        >
          <span class="tw-hotkey">2</span>
          <TownIcon name="dice" :size="14" />
          <span class="tw-hot-label">{{ store.copy.v4.hotbarDice }}</span>
        </button>

        <button
          data-df-ui="town"
          class="tw-hot-slot"
          :title="store.copy.v4.forgeTitle"
          @click="store.worldForgeOpen = true"
        >
          <span class="tw-hotkey">3</span>
          <TownIcon name="seed" :size="14" />
          <span class="tw-hot-label">{{ store.copy.v4.hotbarForge }}</span>
        </button>

        <button
          data-df-ui="town"
          class="tw-hot-slot indigo"
          :title="store.copy.v2.godDirectorBtn"
          @click="store.godDirectorOpen = true"
        >
          <span class="tw-hotkey">4</span>
          <TownIcon name="sparkles" :size="14" />
          <span class="tw-hot-label">{{ store.copy.v2.hotbarDirector }}</span>
        </button>

        <button
          data-df-ui="town"
          class="tw-hot-slot"
          :title="store.copy.v2.dfInviteBtn"
          @click="store.dfImportOpen = true"
        >
          <span class="tw-hotkey">5</span>
          <TownIcon name="plus" :size="14" />
          <span class="tw-hot-label">{{ store.copy.v2.hotbarCards }}</span>
        </button>

        <button
          data-df-ui="town"
          class="tw-hot-slot"
          :title="activeScenarioHud.chronicleLabel"
          @click="store.worldIntroOpen = true"
        >
          <span class="tw-hotkey">6</span>
          <TownIcon name="scroll" :size="14" />
          <span class="tw-hot-label">{{ activeScenarioHud.chronicleLabel }}</span>
          <span v-if="isMysteryMode && totalClueCount > 0" class="tw-clue-seal">{{ unlockedClueCount }}/{{ totalClueCount }}</span>
        </button>
      </div>

      <!-- Brass-Framed Tactical Radar Minimap -->
      <div class="tw-radar-frame" @click="onMinimapClick">
        <div class="tw-radar-inner">
          <img v-if="minimapBgUrl" :src="minimapBgUrl" alt="" class="tw-radar-img" />
          <div
            class="tw-radar-viewbox"
            :style="{
              left: `${store.cameraViewportNorm.x * 100}%`,
              top: `${store.cameraViewportNorm.y * 100}%`,
              width: `${store.cameraViewportNorm.w * 100}%`,
              height: `${store.cameraViewportNorm.h * 100}%`,
            }"
          />
          <span
            v-for="dot in store.minimapDots"
            :key="dot.id"
            class="tw-radar-dot"
            :class="{
              player: dot.isPlayer,
              speaking: dot.isSpeaking,
              followed: dot.isFollowed,
            }"
            :style="{ left: `${dot.nx * 100}%`, top: `${dot.ny * 100}%` }"
          />
        </div>
        <span class="tw-compass-n">N</span>
      </div>
    </div>
</template>

<style scoped>
.tw-corner-bl {
  position: fixed;
  left: 14px;
  bottom: 14px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  transform: scale(var(--tw-ui-scale, 1));
  transform-origin: bottom left;
}

.tw-hotbar {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  width: 274px;
}

.tw-hot-slot {
  position: relative;
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 7px 8px;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  background: linear-gradient(180deg, var(--tw-btn-top), var(--tw-btn-bottom));
  color: var(--tw-parchment);
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  box-shadow: 0 6px 16px rgba(0, 0, 0, 0.24);
  transition: transform 0.12s ease, border-color 0.14s ease, background 0.14s ease;
}
.tw-hot-slot:hover {
  transform: translateY(-1px);
  border-color: #f2cf83;
}
.tw-hot-slot.active {
  background: linear-gradient(180deg, #1b8c68, #126148);
  border-color: #6ee7b7;
  color: #ecfdf5;
}
.tw-hot-slot.indigo {
  border-color: rgba(129, 140, 248, 0.48);
}
.tw-hot-slot.brass {
  border-color: rgba(230, 184, 92, 0.52);
}

.tw-hotkey {
  width: 16px;
  height: 16px;
  border-radius: 4px;
  background: rgba(212, 166, 86, 0.2);
  border: 1px solid rgba(212, 166, 86, 0.42);
  color: #f2cf83;
  font-size: 10px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.tw-hot-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tw-clue-seal {
  margin-left: auto;
  font-size: 10px;
  font-weight: 800;
  padding: 1px 5px;
  border-radius: 99px;
  background: rgba(224, 90, 90, 0.22);
  color: #fca5a5;
}

.tw-radar-frame {
  position: relative;
  width: 264px;
  height: 148px;
  padding: 4px;
  border-radius: 12px;
  background: linear-gradient(145deg, rgba(212, 166, 86, 0.42), rgba(74, 56, 28, 0.55));
  box-shadow: 0 12px 30px rgba(0, 0, 0, 0.58);
  cursor: pointer;
}

.tw-radar-inner {
  position: relative;
  width: 100%;
  height: 100%;
  border-radius: 8px;
  overflow: hidden;
  background: #0d1320;
}

.tw-radar-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0.92;
  display: block;
}

.tw-radar-viewbox {
  position: absolute;
  border: 1.5px solid #f2cf83;
  background: rgba(242, 207, 131, 0.12);
  pointer-events: none;
}

.tw-radar-dot {
  position: absolute;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  transform: translate(-50%, -50%);
  background: #fbbf24;
  border: 1.5px solid #0f141e;
  pointer-events: none;
}
.tw-radar-dot.speaking {
  width: 9px;
  height: 9px;
  background: #f43f5e;
  box-shadow: 0 0 8px rgba(244, 63, 94, 0.85);
}
.tw-radar-dot.followed {
  background: #38bdf8;
}
.tw-radar-dot.player {
  width: 10px;
  height: 10px;
  background: #34d399;
  box-shadow: 0 0 8px rgba(52, 211, 153, 0.9);
}

.tw-compass-n {
  position: absolute;
  top: 7px;
  right: 10px;
  font-family: Georgia, serif;
  font-size: 10px;
  font-weight: 800;
  color: #f2cf83;
  text-shadow: 0 1px 4px #000;
  pointer-events: none;
}

button {
  pointer-events: auto;
}
.tw-hotbar,
.tw-radar-frame {
  pointer-events: auto;
}
</style>

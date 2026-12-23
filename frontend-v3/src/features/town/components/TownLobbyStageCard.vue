<script setup lang="ts">
import { useTownStore } from '../store'
import type { TownSaveSummary, TownThemeSummary } from '../types'
import { lobbyThemeDisplayName } from '../composables/lobbyHelpers'
import { themedStagePreviewUrl } from '../composables/useLobbyPreview'
import TownIcon from './TownIcon.vue'

const props = defineProps<{
  activeTheme: TownThemeSummary
  sortedSaves: TownSaveSummary[]
  launchingThemeId: string
}>()

const emit = defineEmits<{
  enterOrLaunch: [themeId: string]
  openCreate: [themeId: string]
}>()

const store = useTownStore()

function themeDisplayName(theme: TownThemeSummary): string {
  return lobbyThemeDisplayName(theme, store.locale)
}

function existingSaveForTheme(themeId: string): TownSaveSummary | undefined {
  return props.sortedSaves.find((s) => s.themeId === themeId)
}
</script>

<template>
  <!-- Right: Featured Live World Spotlight Card -->
  <article class="lb-stage-card">
    <div class="lb-stage-visual" @click="emit('enterOrLaunch', activeTheme.id)">
      <img
        :src="themedStagePreviewUrl(activeTheme)"
        :alt="themeDisplayName(activeTheme)"
        class="lb-stage-img"
      />
      <div class="lb-stage-grad" />
      <div class="lb-stage-badges">
        <span class="lb-stage-pill">{{ activeTheme.scenarioTitle || activeTheme.subtitle }}</span>
        <span class="lb-stage-pill lb-stage-pill-gold">
          <TownIcon name="users" :size="12" />
          <span>{{ store.copy.v2.castCountBadge(activeTheme.characterCount || 6) }}</span>
        </span>
      </div>
      <div class="lb-stage-title-overlay">
        <h2>{{ themeDisplayName(activeTheme) }}</h2>
        <span v-if="store.locale !== 'en' && activeTheme.name_en" class="lb-stage-en">
          {{ activeTheme.name_en }}
        </span>
      </div>
    </div>

    <div class="lb-stage-body">
      <p class="lb-stage-hook">{{ activeTheme.scenarioHook || activeTheme.subtitle }}</p>

      <div class="lb-stage-footer">
        <!-- Overlapping Pixel-Art Cast Avatars -->
        <div v-if="activeTheme.defaultCast?.length" class="lb-cast-avatars">
          <img
            v-for="member in activeTheme.defaultCast.slice(0, 7)"
            :key="member.id"
            :src="member.avatarUrl"
            :alt="member.name"
            :title="`${member.name} · ${member.roleTitle}`"
            class="lb-cast-ava"
          />
        </div>

        <div class="lb-stage-actions">
          <button
            data-df-ui="town"
            class="town-btn"
            @click="emit('openCreate', activeTheme.id)"
          >
            <TownIcon name="sliders" :size="13" />
            <span>{{ store.copy.v2.lobbyCustomizeWorldBtn }}</span>
          </button>
          <button
            data-df-ui="town"
            class="town-btn town-btn-green"
            :disabled="launchingThemeId === activeTheme.id"
            @click="emit('enterOrLaunch', activeTheme.id)"
          >
            <TownIcon name="play" :size="13" />
            <span>
              {{
                existingSaveForTheme(activeTheme.id)
                  ? store.copy.v2.lobbyResumeWorldBtn
                  : store.copy.v2.lobbyPlayWorldBtn
              }}
            </span>
          </button>
        </div>
      </div>
    </div>
  </article>
</template>

<style scoped>
/* Right Featured Spotlight Card */
.lb-stage-card {
  display: flex;
  flex-direction: column;
  border-radius: 18px;
  overflow: hidden;
  background: linear-gradient(180deg, var(--tw-surface-top) 0%, var(--tw-surface-bottom) 100%);
  border: 1px solid var(--tw-brass-dim);
  box-shadow: 0 18px 46px rgba(0, 0, 0, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.08);
}

.lb-stage-visual {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  overflow: hidden;
  cursor: pointer;
  background: #0d121d;
}

.lb-stage-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  transition: transform 0.4s ease;
}

.lb-stage-visual:hover .lb-stage-img {
  transform: scale(1.03);
}

.lb-stage-grad {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    180deg,
    rgba(8, 11, 18, 0.25) 0%,
    rgba(8, 11, 18, 0.05) 45%,
    rgba(12, 16, 26, 0.92) 100%
  );
  pointer-events: none;
}

.lb-stage-badges {
  position: absolute;
  top: 12px;
  left: 14px;
  right: 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  pointer-events: none;
}

.lb-stage-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 99px;
  background: rgba(12, 16, 26, 0.78);
  backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.16);
  color: #f4ebd8;
  font-size: 11.5px;
  font-weight: 700;
}

.lb-stage-pill-gold {
  color: #f5d88f;
  border-color: rgba(212, 166, 86, 0.48);
}

.lb-stage-title-overlay {
  position: absolute;
  left: 16px;
  right: 16px;
  bottom: 12px;
  display: flex;
  align-items: baseline;
  gap: 10px;
  pointer-events: none;
}

.lb-stage-title-overlay h2 {
  margin: 0;
  font-size: 22px;
  font-weight: 800;
  color: #fffaf0;
  text-shadow: 0 2px 12px rgba(0, 0, 0, 0.75);
}

.lb-stage-en {
  font-size: 12.5px;
  font-weight: 600;
  color: rgba(244, 235, 216, 0.78);
  text-shadow: 0 1px 6px rgba(0, 0, 0, 0.75);
}

.lb-stage-body {
  padding: 14px 16px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  flex: 1;
}

.lb-stage-hook {
  margin: 0;
  font-size: 13px;
  line-height: 1.58;
  color: var(--tw-parchment-muted);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.lb-stage-footer {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.lb-cast-avatars {
  display: flex;
  align-items: center;
}

.lb-cast-ava {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  object-fit: cover;
  border: 2px solid var(--tw-surface-bottom);
  box-shadow: 0 0 0 1px var(--tw-brass-dim);
  background: var(--tw-input-bg);
  margin-left: -7px;
  transition: transform 0.15s ease, z-index 0.15s ease;
}

.lb-cast-ava:first-child {
  margin-left: 0;
}

.lb-cast-ava:hover {
  transform: translateY(-3px) scale(1.14);
  z-index: 3;
}

.lb-stage-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}
</style>

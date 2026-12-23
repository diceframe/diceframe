<script setup lang="ts">
import { useTownStore } from '../store'
import type { TownSaveSummary, TownThemeSummary } from '../types'
import { lobbyThemeDisplayName } from '../composables/lobbyHelpers'
import { themedCardThumbUrl } from '../composables/useLobbyPreview'
import TownIcon from './TownIcon.vue'

const props = defineProps<{
  featuredThemes: TownThemeSummary[]
  activeTheme: TownThemeSummary | null
  latestSave: TownSaveSummary | null
  sortedSaves: TownSaveSummary[]
  launchingThemeId: string
}>()

const emit = defineEmits<{
  selectTheme: [id: string]
  enterTown: [id: string]
  enterOrLaunch: [themeId: string]
  openCreate: [themeId?: string]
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
  <!-- Left: Title, Quick CTAs & 4 World Switchers -->
  <div class="lb-hero-left">
    <div class="lb-hero-copy">
      <span class="lb-eyebrow">
        <TownIcon name="sparkles" :size="12" />
        <span>{{ store.copy.v2.lobbyWorldsSectionLabel }}</span>
      </span>
      <h1>{{ store.copy.v2.lobbyFeaturedTitle }}</h1>
      <p>{{ store.copy.v2.lobbyFeaturedSub }}</p>
    </div>

    <!-- Primary CTA Bar (Always above the fold!) -->
    <div class="lb-primary-ctas">
      <button
        v-if="latestSave"
        data-df-ui="town"
        class="town-btn town-btn-brass lb-cta-lg"
        @click="emit('enterTown', latestSave.id)"
      >
        <TownIcon name="play" :size="14" />
        <span>{{ store.copy.v2.lobbyContinueLatestLabel }} · {{ latestSave.name }}</span>
      </button>
      <button
        v-else-if="activeTheme"
        data-df-ui="town"
        class="town-btn town-btn-brass lb-cta-lg"
        :disabled="launchingThemeId === activeTheme.id"
        @click="emit('enterOrLaunch', activeTheme.id)"
      >
        <TownIcon name="play" :size="14" />
        <span>{{ store.copy.v2.lobbyPlayWorldBtn }} · {{ themeDisplayName(activeTheme) }}</span>
      </button>

      <button
        data-df-ui="town"
        class="town-btn town-btn-indigo lb-cta-lg"
        @click="emit('openCreate', activeTheme?.id)"
      >
        <TownIcon name="plus" :size="14" />
        <span>{{ store.copy.lobbyNewTown }}</span>
      </button>
    </div>

    <!-- Interactive 4-World Selector Grid -->
    <div class="lb-world-picker">
      <button
        v-for="theme in featuredThemes"
        :key="theme.id"
        data-df-ui="town"
        class="lb-world-tab"
        :class="{ active: activeTheme?.id === theme.id }"
        @click="emit('selectTheme', theme.id)"
        @dblclick="emit('enterOrLaunch', theme.id)"
      >
        <img
          :src="themedCardThumbUrl(theme)"
          :alt="themeDisplayName(theme)"
          class="lb-tab-thumb"
        />
        <div class="lb-tab-meta">
          <div class="lb-tab-name-row">
            <strong>{{ themeDisplayName(theme) }}</strong>
            <span
              v-if="existingSaveForTheme(theme.id)"
              class="lb-tab-saved-dot"
              :title="store.copy.v2.lobbyResumeWorldBtn"
            />
          </div>
          <small>{{ theme.scenarioTitle || theme.subtitle }}</small>
        </div>
      </button>
    </div>
  </div>
</template>

<style scoped>
.lb-hero-left {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 18px;
}

.lb-hero-copy {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.lb-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  align-self: flex-start;
  padding: 4px 10px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
  font-size: 11.5px;
  font-weight: 800;
  letter-spacing: 0.04em;
}

.lb-hero-copy h1 {
  margin: 2px 0 0;
  font-size: clamp(24px, 2.7vw, 34px);
  font-weight: 800;
  line-height: 1.18;
  letter-spacing: -0.01em;
  color: var(--tw-parchment);
}

.lb-hero-copy p {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--tw-parchment-muted);
}

.lb-primary-ctas {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.lb-cta-lg {
  height: 40px !important;
  min-height: 40px !important;
  padding: 0 18px !important;
  font-size: 13px !important;
  border-radius: 11px !important;
}

/* 4-World Compact Picker Grid */
.lb-world-picker {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.lb-world-tab {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px;
  border-radius: 12px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease, transform 0.14s ease, box-shadow 0.16s ease;
}

.lb-world-tab:hover {
  border-color: var(--tw-brass-bright);
  transform: translateY(-1px);
}

.lb-world-tab.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.28), inset 0 0 0 1px rgba(243, 210, 133, 0.25);
}

.lb-tab-thumb {
  width: 64px;
  height: 44px;
  border-radius: 8px;
  object-fit: cover;
  flex-shrink: 0;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: #0d121d;
}

.lb-tab-meta {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.lb-tab-name-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.lb-tab-name-row strong {
  font-size: 13px;
  font-weight: 800;
  color: var(--tw-parchment);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lb-tab-saved-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #34d399;
  box-shadow: 0 0 6px rgba(52, 211, 153, 0.75);
  flex-shrink: 0;
}

.lb-tab-meta small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (max-width: 600px) {
  .lb-world-picker {
    grid-template-columns: 1fr;
  }
}
</style>

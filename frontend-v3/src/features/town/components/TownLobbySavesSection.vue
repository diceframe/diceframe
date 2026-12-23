<script setup lang="ts">
import { useTownStore } from '../store'
import type { TownSaveSummary, TownThemeSummary } from '../types'
import { lobbyThemeDisplayName } from '../composables/lobbyHelpers'
import { saveCardThumbUrl } from '../composables/useLobbyPreview'
import TownIcon from './TownIcon.vue'

defineProps<{
  sortedSaves: TownSaveSummary[]
  activeTheme: TownThemeSummary | null
}>()

const emit = defineEmits<{
  openCreate: [themeId?: string]
  enterTown: [id: string]
  deleteSave: [id: string]
}>()

const store = useTownStore()

function themeById(id: string): TownThemeSummary | undefined {
  return store.themes.find((t) => t.id === id)
}

function themeLabelForId(id: string): string {
  const found = themeById(id)
  if (!found) return id
  return lobbyThemeDisplayName(found, store.locale)
}

function saveCardThumb(save: TownSaveSummary): string {
  return saveCardThumbUrl(save, themeById(save.themeId))
}
</script>

<template>
  <!-- ZONE 2: Saved Timelines -->
  <section class="lb-saves-section">
    <div class="lb-saves-head">
      <div class="lb-saves-title">
        <TownIcon name="scroll" :size="16" />
        <h3>{{ store.copy.v2.lobbySavedTimelinesTitle }}</h3>
        <span class="lb-count-pill">{{ sortedSaves.length }}</span>
      </div>
      <button
        data-df-ui="town"
        class="town-btn town-btn-sm"
        @click="emit('openCreate', activeTheme?.id)"
      >
        <TownIcon name="plus" :size="12" />
        <span>{{ store.copy.lobbyNewTown }}</span>
      </button>
    </div>

    <div v-if="sortedSaves.length === 0" class="lb-empty-card">
      <p>{{ store.copy.lobbyEmptyHint }}</p>
      <button
        data-df-ui="town"
        class="town-btn town-btn-brass"
        @click="emit('openCreate', activeTheme?.id)"
      >
        <TownIcon name="sparkles" :size="14" />
        <span>{{ store.copy.v2.lobbyEmptyCtaBtn }}</span>
      </button>
    </div>

    <div v-else class="lb-save-grid">
      <div v-for="save in sortedSaves" :key="save.id" class="lb-save-card">
        <img
          :src="saveCardThumb(save)"
          :alt="save.name"
          class="lb-save-thumb"
          @click="emit('enterTown', save.id)"
        />
        <div class="lb-save-meta" @click="emit('enterTown', save.id)">
          <div class="lb-save-name">
            <strong>{{ save.name }}</strong>
            <span class="lb-theme-tag">{{ themeLabelForId(save.themeId) }}</span>
          </div>
          <small>{{ store.copy.v2.lobbySaveMeta(save.day, save.npcCount || 6, save.seed) }}</small>
        </div>
        <div class="lb-save-btns">
          <button
            data-df-ui="town"
            class="town-btn town-btn-sm town-btn-green"
            @click="emit('enterTown', save.id)"
          >
            <span>{{ store.copy.lobbyEnter }}</span>
          </button>
          <button
            data-df-ui="town"
            class="lb-icon-del"
            :title="store.copy.lobbyDelete"
            :aria-label="store.copy.lobbyDelete"
            @click="emit('deleteSave', save.id)"
          >
            <TownIcon name="trash" :size="14" />
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
/* ── Zone 2: Saved Timelines ── */
.lb-saves-section {
  padding: 16px 18px 18px;
  border-radius: 16px;
  background: linear-gradient(180deg, var(--tw-surface-top) 0%, var(--tw-surface-bottom) 100%);
  border: 1px solid var(--tw-brass-dim);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.24);
}

.lb-saves-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 14px;
}

.lb-saves-title {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--tw-brass-bright);
}

.lb-saves-title h3 {
  margin: 0;
  font-size: 14.5px;
  font-weight: 800;
  color: var(--tw-parchment);
}

.lb-count-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 22px;
  height: 20px;
  padding: 0 6px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
  font-size: 11px;
  font-weight: 800;
}

.lb-empty-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 26px 16px;
  border-radius: 12px;
  border: 1px dashed var(--tw-brass-dim);
  background: var(--tw-input-bg);
  text-align: center;
}

.lb-empty-card p {
  margin: 0;
  font-size: 13px;
  color: var(--tw-parchment-muted);
}

.lb-save-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
  gap: 12px;
}

.lb-save-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  transition: border-color 0.16s ease, transform 0.14s ease, box-shadow 0.16s ease;
}

.lb-save-card:hover {
  border-color: var(--tw-brass-bright);
  transform: translateY(-1px);
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.22);
}

.lb-save-thumb {
  width: 78px;
  height: 50px;
  border-radius: 8px;
  object-fit: cover;
  flex-shrink: 0;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: #0d121d;
  cursor: pointer;
}

.lb-save-meta {
  min-width: 0;
  flex: 1;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.lb-save-name {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.lb-save-name strong {
  font-size: 13.5px;
  font-weight: 800;
  color: var(--tw-parchment);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lb-theme-tag {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 7px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
  white-space: nowrap;
  flex-shrink: 0;
}

.lb-save-meta small {
  font-size: 11.5px;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lb-save-btns {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.lb-icon-del {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  padding: 0;
  border-radius: 9px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--tw-parchment-muted);
  cursor: pointer;
  transition: color 0.15s ease, background 0.15s ease, border-color 0.15s ease;
}

.lb-icon-del:hover {
  color: #fca5a5;
  background: rgba(168, 50, 50, 0.22);
  border-color: rgba(252, 165, 165, 0.38);
}

@media (max-width: 600px) {
  .lb-save-grid {
    grid-template-columns: 1fr;
  }
}
</style>

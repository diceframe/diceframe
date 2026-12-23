<script setup lang="ts">
import type { CharacterPortrait } from '@/api/types'
import PortraitImage from '@/components/PortraitImage.vue'
import { useWizardContext } from '../../wizard/wizardContext'
import TownIcon from '../TownIcon.vue'
import WizardCastEditor from './WizardCastEditor.vue'

const {
  store,
  activeTab,
  castList,
  editingNpcId,
  editingNpc,
  addBlankNpc,
  generatingNpc,
  handleAiGenerateNpc,
  handleForgeCastEnsemble,
  showDfCardPicker,
  clearAllCast,
  loadDefaultCastForTheme,
  themeId,
  dfCardQuery,
  filteredDfCards,
  isDfCardInCast,
  importDfCardIntoCast,
} = useWizardContext()
</script>

<template>
  <div v-if="activeTab === 'cast'" class="folio-stack">
    <div class="cast-toolbar">
      <span class="block-label">{{ store.copy.v4.castRosterTitle(castList.length) }}</span>
      <div class="chip-wrap">
        <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="addBlankNpc">
          <TownIcon name="plus" :size="12" />
          <span>{{ store.copy.v4.castAddBlankBtn }}</span>
        </button>
        <button data-df-ui="town" class="town-btn town-btn-sm town-btn-indigo" :disabled="generatingNpc" @click="handleAiGenerateNpc">
          <TownIcon name="sparkles" :size="12" />
          <span>{{ store.copy.v4.castAiGenBtn }}</span>
        </button>
        <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" :disabled="generatingNpc" @click="handleForgeCastEnsemble">
          <TownIcon name="dice" :size="12" />
          <span>{{ store.copy.v4.castForgeEnsembleBtn }}</span>
        </button>
        <button
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-brass': showDfCardPicker }"
          @click="showDfCardPicker = !showDfCardPicker"
        >
          <TownIcon name="card" :size="12" />
          <span>{{ store.copy.v4.castImportDfBtn }} ({{ store.dfCharacters.length }})</span>
        </button>
        <button data-df-ui="town" class="town-btn town-btn-sm" @click="clearAllCast">
          {{ store.copy.v4.castClearAllBtn }}
        </button>
        <button data-df-ui="town" class="town-btn town-btn-sm" @click="loadDefaultCastForTheme(themeId)">
          {{ store.copy.v4.castRestoreDefaultBtn }}
        </button>
      </div>
    </div>

    <!-- DiceFrame Character Card Importer Panel -->
    <div v-if="showDfCardPicker" class="df-picker-box">
      <div class="df-picker-head">
        <strong>
          <TownIcon name="card" :size="13" />
          <span>{{ store.copy.v4.castDfPickerTitle }} ({{ store.dfCharacters.length }})</span>
        </strong>
        <button data-df-ui="town" class="town-btn town-btn-sm" @click="showDfCardPicker = false">
          <TownIcon name="close" :size="12" />
        </button>
      </div>
      <p v-if="store.dfCharacters.length === 0" class="muted-note">
        {{ store.copy.v4.castDfEmptyHint }}
      </p>
      <template v-else>
        <input
          v-model="dfCardQuery"
          type="text"
          class="df-picker-search"
          :placeholder="store.copy.v4.castDfSearchPlaceholder"
        />
        <p v-if="filteredDfCards.length === 0" class="muted-note">
          {{ store.copy.v4.castDfNoMatch }}
        </p>
        <div v-else class="df-picker-grid">
          <div
            v-for="card in filteredDfCards"
            :key="card.id"
            class="df-card-tile"
            :class="{ added: isDfCardInCast(card.id) }"
          >
            <img v-if="card.avatarUrl" :src="card.avatarUrl" :alt="card.name" class="df-card-ava" />
            <PortraitImage
              v-else-if="card.portrait"
              :portrait="(card.portrait as CharacterPortrait)"
              :name="card.name"
              :size="36"
              class="df-card-ava-comp"
            />
            <span v-else class="df-card-ava fallback">{{ card.name.slice(0, 1) }}</span>
            <div class="df-card-meta">
              <strong>{{ card.name }}</strong>
              <small>{{ card.roleTitle || card.summary || 'DiceFrame' }}</small>
            </div>
            <button
              data-df-ui="town"
              class="town-btn town-btn-sm"
              :class="isDfCardInCast(card.id) ? 'town-btn-green' : 'town-btn-brass'"
              @click="importDfCardIntoCast(card)"
            >
              <span>{{ isDfCardInCast(card.id) ? store.copy.v4.castDfAddedBadge : store.copy.v4.castDfAddBtn }}</span>
            </button>
          </div>
        </div>
      </template>
    </div>

    <div v-if="castList.length === 0" class="story-scroll-card">
      <p>{{ store.copy.v4.castEmptyHint }}</p>
    </div>

    <div v-else class="cast-studio-split">
      <!-- Roster List -->
      <div class="cast-list-col">
        <button
          v-for="npc in castList"
          :key="npc.id"
          data-df-ui="town"
          class="cast-roster-btn"
          :class="{ active: editingNpcId === npc.id }"
          @click="editingNpcId = npc.id"
        >
          <img v-if="npc.avatarUrl" :src="npc.avatarUrl" :alt="npc.name" class="cast-ava-sm" />
          <span v-else class="cast-ava-fallback">{{ npc.name.slice(0, 1) }}</span>
          <div class="cast-roster-meta">
            <strong>{{ npc.name }}</strong>
            <small>{{ npc.roleTitle }}</small>
          </div>
        </button>
      </div>

      <WizardCastEditor v-if="editingNpc" />
    </div>
  </div>
</template>

<style scoped>
.folio-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.compact-strip {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.strip-field,
.section-block {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.strip-field > span,
.block-label {
  font-size: 12px;
  font-weight: 700;
  color: var(--tw-parchment-muted);
}
.inline-row {
  display: flex;
  gap: 8px;
}
.inline-row input {
  flex: 1;
}
.chip-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
/* FULL CAST EDITOR */
.cast-toolbar {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.df-picker-box {
  padding: 11px 12px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.df-picker-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.df-picker-head strong {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--tw-brass-bright);
}
.df-picker-search {
  width: 100%;
  padding: 6px 10px !important;
  font-size: 12px !important;
}
.df-picker-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
  max-height: 196px;
  overflow-y: auto;
  padding-right: 2px;
}
.df-card-tile {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 8px;
  border-radius: 10px;
  background: var(--tw-surface-2);
  border: 1px solid var(--tw-brass-dim);
  min-width: 0;
}
.df-card-tile.added {
  border-color: rgba(52, 211, 153, 0.55);
}
.df-card-ava,
.df-card-ava-comp {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  object-fit: cover;
  flex-shrink: 0;
  overflow: hidden;
}
.df-card-ava.fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--tw-brass-faint);
  font-weight: 800;
  font-size: 14px;
  color: var(--tw-brass-bright);
}
.df-card-meta {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.df-card-meta strong {
  font-size: 12.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.df-card-meta small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cast-studio-split {
  display: grid;
  grid-template-columns: 204px 1fr;
  gap: 12px;
  align-items: start;
}
.cast-list-col {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 410px;
  overflow-y: auto;
}
.cast-roster-btn {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 7px 9px;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  text-align: left;
  cursor: pointer;
}
.cast-roster-btn.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.cast-ava-sm,
.cast-ava-fallback {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  object-fit: cover;
  flex-shrink: 0;
}
.cast-ava-fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--tw-brass-faint);
  font-weight: 800;
}
.cast-roster-meta {
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.cast-roster-meta strong {
  font-size: 12.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cast-roster-meta small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.story-scroll-card,
.grimoire-box {
  padding: 13px 15px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.story-scroll-card p,
.muted-note {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--tw-parchment-muted);
}
@media (max-width: 880px) {
  .cast-studio-split {
    grid-template-columns: 1fr;
  }
}
</style>

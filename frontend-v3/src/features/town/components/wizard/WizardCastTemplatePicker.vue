<script setup lang="ts">
import type { CharacterPortrait } from '@/api/types'
import PortraitImage from '@/components/PortraitImage.vue'
import { useWizardContext } from '../../wizard/wizardContext'
import TownIcon from '../TownIcon.vue'

const {
  store,
  showNpcTemplatePicker,
  npcTplTab,
  allBuiltinTemplates,
  npcTplWorldFilter,
  npcTplQuery,
  filteredBuiltinTemplates,
  applyBuiltinTemplate,
  filteredTplDfCards,
  applyDfCardToEditingNpc,
} = useWizardContext()
</script>

<template>
  <div v-if="showNpcTemplatePicker" class="cast-tpl-drawer">
    <div class="cast-tpl-top">
      <div class="chip-wrap">
        <button
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-brass': npcTplTab === 'builtin' }"
          @click="npcTplTab = 'builtin'"
        >
          <span>{{ store.copy.v4.castTplTabBuiltin }} ({{ allBuiltinTemplates.length }})</span>
        </button>
        <button
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-brass': npcTplTab === 'df' }"
          @click="npcTplTab = 'df'"
        >
          <span>{{ store.copy.v4.castTplTabDf }} ({{ store.dfCharacters.length }})</span>
        </button>
      </div>
      <button data-df-ui="town" class="town-btn town-btn-sm" @click="showNpcTemplatePicker = false">
        <TownIcon name="close" :size="12" />
      </button>
    </div>

    <div v-if="npcTplTab === 'builtin'" class="chip-wrap">
      <button
        data-df-ui="town"
        class="cast-tpl-chip"
        :class="{ active: npcTplWorldFilter === 'all' }"
        @click="npcTplWorldFilter = 'all'"
      >
        {{ store.copy.v4.castTplAllWorlds }}
      </button>
      <button
        v-for="th in store.themes"
        :key="th.id"
        data-df-ui="town"
        class="cast-tpl-chip"
        :class="{ active: npcTplWorldFilter === th.id }"
        @click="npcTplWorldFilter = th.id"
      >
        {{ store.locale === 'en' ? (th.name_en || th.name) : th.name }}
      </button>
      <button
        data-df-ui="town"
        class="cast-tpl-chip"
        :class="{ active: npcTplWorldFilter === 'universal' }"
        @click="npcTplWorldFilter = 'universal'"
      >
        {{ store.copy.v4.wizardTemplateUniversalTab }}
      </button>
    </div>

    <input
      v-model="npcTplQuery"
      type="text"
      class="df-picker-search"
      :placeholder="store.copy.v4.castTplSearchPlaceholder"
    />

    <template v-if="npcTplTab === 'builtin'">
      <p v-if="filteredBuiltinTemplates.length === 0" class="muted-note">
        {{ store.copy.v4.castDfNoMatch }}
      </p>
      <div v-else class="cast-tpl-grid">
        <button
          v-for="(tpl, idx) in filteredBuiltinTemplates"
          :key="`${tpl.worldId}-${tpl.id}-${idx}`"
          data-df-ui="town"
          class="cast-tpl-card"
          @click="applyBuiltinTemplate(tpl)"
        >
          <img v-if="tpl.avatarUrl" :src="tpl.avatarUrl" :alt="tpl.name" class="df-card-ava" />
          <span v-else class="df-card-ava fallback">{{ tpl.name.slice(0, 1) }}</span>
          <div class="df-card-meta">
            <strong>{{ tpl.name }}</strong>
            <small>{{ tpl.roleTitle }} · {{ tpl.worldName }}</small>
          </div>
        </button>
      </div>
    </template>

    <template v-else>
      <p v-if="store.dfCharacters.length === 0" class="muted-note">
        {{ store.copy.v4.castDfEmptyHint }}
      </p>
      <p v-else-if="filteredTplDfCards.length === 0" class="muted-note">
        {{ store.copy.v4.castDfNoMatch }}
      </p>
      <div v-else class="cast-tpl-grid">
        <button
          v-for="card in filteredTplDfCards"
          :key="card.id"
          data-df-ui="town"
          class="cast-tpl-card"
          @click="applyDfCardToEditingNpc(card)"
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
        </button>
      </div>
    </template>
  </div>
</template>

<style scoped>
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
.df-picker-search {
  width: 100%;
  padding: 6px 10px !important;
  font-size: 12px !important;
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
.cast-tpl-drawer {
  padding: 10px 11px;
  border-radius: 10px;
  background: var(--tw-surface-2);
  border: 1px dashed var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.cast-tpl-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.cast-tpl-chip {
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment-muted);
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}
.cast-tpl-chip.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
  color: var(--tw-brass-bright);
}
.cast-tpl-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  max-height: 176px;
  overflow-y: auto;
  padding-right: 2px;
}
.cast-tpl-card {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border-radius: 9px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  text-align: left;
  cursor: pointer;
  min-width: 0;
  transition: border-color 0.14s ease, background 0.14s ease;
}
.cast-tpl-card:hover {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.story-scroll-card p,
.muted-note {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--tw-parchment-muted);
}
</style>

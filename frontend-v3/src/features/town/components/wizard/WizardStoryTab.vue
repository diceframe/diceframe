<script setup lang="ts">
import { useWizardContext } from '../../wizard/wizardContext'
import TownIcon from '../TownIcon.vue'

const {
  store,
  activeTab,
  scenarioSource,
  activeThemeObj,
  tweakBuiltinScenario,
  scenarioPrompt,
  generatingScenario,
  handleGenerateScenario,
  customScenarioTitle,
  customScenarioHook,
  customScenarioPhases,
  selectedAdventureId,
  customLoreEntries,
  selectedLorebooks,
  activeLoreDrawer,
  toggleLoreDrawer,
  handleLoreFileUpload,
  loreAiTopic,
  generatingLore,
  handleGenerateLore,
  loreTitle,
  loreKeywords,
  loreBody,
  addManualLore,
  selectedDfLorebookObjs,
  toggleLorebook,
  removeLore,
} = useWizardContext()
</script>

<template>
  <div v-if="activeTab === 'story'" class="folio-stack">
    <!-- Section A: Opening Scenario -->
    <div class="story-scroll-card">
      <div class="story-card-head">
        <span class="block-label">{{ store.copy.v4.wizardScenarioSourceLabel }}</span>
        <div class="story-seg-bar">
          <button
            data-df-ui="town"
            class="story-seg-btn"
            :class="{ active: scenarioSource === 'builtin' }"
            @click="scenarioSource = 'builtin'"
          >
            {{ store.copy.v4.wizardScenarioBuiltin }}
          </button>
          <button
            data-df-ui="town"
            class="story-seg-btn"
            :class="{ active: scenarioSource === 'custom' }"
            @click="scenarioSource = 'custom'"
          >
            {{ store.copy.v4.wizardScenarioCustom }}
          </button>
          <button
            data-df-ui="town"
            class="story-seg-btn"
            :class="{ active: scenarioSource === 'df_adventure' }"
            @click="scenarioSource = 'df_adventure'"
          >
            {{ store.copy.v4.wizardScenarioDfAdv }} ({{ store.dfAdventures.length }})
          </button>
        </div>
      </div>

      <!-- Built-in Scenario with 1-Click Tweak -->
      <div v-if="scenarioSource === 'builtin'" class="story-preview-block">
        <div class="story-preview-top">
          <strong>{{ activeThemeObj?.scenarioTitle || activeThemeObj?.name }}</strong>
          <button data-df-ui="town" class="town-btn town-btn-sm" @click="tweakBuiltinScenario">
            <TownIcon name="sliders" :size="11" />
            <span>{{ store.copy.v4.wizardScenarioEditPresetBtn }}</span>
          </button>
        </div>
        <p>{{ activeThemeObj?.scenarioHook || activeThemeObj?.subtitle }}</p>
      </div>

      <!-- Custom / AI-Generated Scenario -->
      <div v-if="scenarioSource === 'custom'" class="folio-stack">
        <div class="inline-row">
          <input v-model="scenarioPrompt" type="text" :placeholder="store.copy.v4.wizardScenarioPromptPlaceholder" />
          <button data-df-ui="town" class="town-btn town-btn-sm town-btn-indigo" :disabled="generatingScenario" @click="handleGenerateScenario">
            <TownIcon name="sparkles" :size="12" />
            <span>{{ generatingScenario ? '...' : store.copy.v4.wizardScenarioGenBtn }}</span>
          </button>
        </div>
        <label class="strip-field">
          <span>{{ store.copy.v4.wizardScenarioTitleLabel }}</span>
          <input v-model="customScenarioTitle" type="text" />
        </label>
        <label class="strip-field">
          <span>{{ store.copy.v4.wizardScenarioHookLabel }}</span>
          <textarea v-model="customScenarioHook" rows="2" />
        </label>
        <div v-if="customScenarioPhases.length > 0" class="story-phases-row">
          <span class="story-phases-label">{{ store.copy.v4.wizardScenarioPhasesLabel }}</span>
          <div class="chip-wrap">
            <span v-for="(ph, idx) in customScenarioPhases" :key="idx" class="story-phase-pill">
              {{ idx + 1 }}. {{ ph }}
            </span>
          </div>
        </div>
      </div>

      <!-- DF Adventure Import -->
      <div v-if="scenarioSource === 'df_adventure'">
        <div v-if="store.dfAdventures.length === 0" class="muted-note">{{ store.copy.v4.wizardNoDfAdventures }}</div>
        <div v-else class="mode-triptych">
          <button
            v-for="adv in store.dfAdventures"
            :key="adv.id"
            data-df-ui="town"
            class="rpg-tile"
            :class="{ active: selectedAdventureId === adv.id }"
            @click="selectedAdventureId = adv.id"
          >
            <strong>{{ adv.title }}</strong>
            <small>{{ adv.summary || adv.ruleId }}</small>
          </button>
        </div>
      </div>
    </div>

    <!-- Section B: Worldbook & Lore -->
    <div class="grimoire-box">
      <div class="lore-card-head">
        <div class="lore-head-copy">
          <div class="lore-title-row">
            <strong>{{ store.copy.v4.wizardLoreTitle }}</strong>
            <span class="lore-summary-pill">
              {{ store.copy.v4.wizardLoreSummary(customLoreEntries.length, selectedLorebooks.length) }}
            </span>
          </div>
          <p class="muted-note">{{ store.copy.v4.wizardLoreSub }}</p>
        </div>
        <div class="lore-toolbar">
          <button
            data-df-ui="town"
            class="town-btn town-btn-sm town-btn-indigo"
            @click="toggleLoreDrawer('ai')"
          >
            <TownIcon name="sparkles" :size="12" />
            <span>{{ store.copy.v4.wizardLoreAiBtn }}</span>
          </button>
          <button
            data-df-ui="town"
            class="town-btn town-btn-sm"
            :class="{ 'town-btn-brass': activeLoreDrawer === 'manual' }"
            @click="toggleLoreDrawer('manual')"
          >
            <TownIcon name="plus" :size="12" />
            <span>{{ store.copy.v4.wizardLoreManualBtn }}</span>
          </button>
          <label class="town-btn town-btn-sm">
            <span>{{ store.copy.v4.wizardLoreImportBtn }}</span>
            <input type="file" accept=".txt,.md,.json" hidden @change="handleLoreFileUpload" />
          </label>
          <button
            v-if="store.dfLorebooks.length > 0"
            data-df-ui="town"
            class="town-btn town-btn-sm"
            :class="{ 'town-btn-brass': activeLoreDrawer === 'df' }"
            @click="toggleLoreDrawer('df')"
          >
            <TownIcon name="book" :size="12" />
            <span>{{ store.copy.v4.wizardLoreDfToggle }} ({{ store.dfLorebooks.length }})</span>
          </button>
        </div>
      </div>

      <!-- Mutually Exclusive Add Drawers -->
      <div v-if="activeLoreDrawer === 'ai'" class="inline-row drawer-panel">
        <input v-model="loreAiTopic" type="text" :placeholder="store.copy.v4.wizardLoreAiTopicPlaceholder" />
        <button data-df-ui="town" class="town-btn town-btn-sm town-btn-indigo" :disabled="generatingLore" @click="handleGenerateLore">
          <span>{{ generatingLore ? '...' : store.copy.v4.wizardLoreAiBtn }}</span>
        </button>
      </div>

      <div v-else-if="activeLoreDrawer === 'manual'" class="drawer-panel folio-stack">
        <div class="compact-strip">
          <input v-model="loreTitle" type="text" :placeholder="store.copy.v4.wizardLoreEntryTitlePlaceholder" />
          <input v-model="loreKeywords" type="text" :placeholder="store.copy.v4.wizardLoreEntryKwPlaceholder" />
        </div>
        <div class="inline-row">
          <input v-model="loreBody" type="text" :placeholder="store.copy.v4.wizardLoreEntryBodyPlaceholder" />
          <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="addManualLore">
            <span>{{ store.copy.v4.wizardLoreAddEntryBtn }}</span>
          </button>
        </div>
      </div>

      <div v-else-if="activeLoreDrawer === 'df' && store.dfLorebooks.length > 0" class="chip-wrap drawer-panel">
        <button
          v-for="lb in store.dfLorebooks"
          :key="lb.id"
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-green': selectedLorebooks.includes(lb.id) }"
          @click="toggleLorebook(lb.id)"
        >
          <span>{{ lb.name }} ({{ lb.entryCount }})</span>
        </button>
      </div>

      <!-- Always-Visible Linked DF Lorebooks Chips -->
      <div v-if="selectedDfLorebookObjs.length > 0" class="linked-df-row">
        <span class="story-phases-label">{{ store.copy.v4.wizardLoreLinkedDfLabel }}</span>
        <div class="chip-wrap">
          <button
            v-for="lb in selectedDfLorebookObjs"
            :key="lb.id"
            data-df-ui="town"
            class="linked-df-chip"
            @click="toggleLorebook(lb.id)"
          >
            <span>{{ lb.name }} ({{ lb.entryCount }})</span>
            <TownIcon name="close" :size="10" />
          </button>
        </div>
      </div>

      <!-- Active Custom / AI / Imported Lore Entries -->
      <div v-if="customLoreEntries.length === 0 && selectedDfLorebookObjs.length === 0" class="muted-note">
        {{ store.copy.v4.wizardLoreEmpty }}
      </div>
      <div v-else-if="customLoreEntries.length > 0" class="lore-shelf">
        <div v-for="entry in customLoreEntries" :key="entry.id" class="lore-slip">
          <div class="lore-slip-body">
            <div class="lore-slip-head">
              <strong>{{ entry.title }}</strong>
              <span v-if="entry.keywords?.length" class="lore-kw-tag">{{ entry.keywords.slice(0, 3).join(' · ') }}</span>
            </div>
            <small>{{ entry.content.slice(0, 110) }}</small>
          </div>
          <button data-df-ui="town" class="town-btn town-btn-sm" @click="removeLore(entry.id)">
            <TownIcon name="close" :size="11" />
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.folio-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.mode-triptych {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 9px;
}
.rpg-tile {
  text-align: left;
  padding: 10px 11px;
  border-radius: 12px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.rpg-tile.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.rpg-tile small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
  line-height: 1.4;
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
.story-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.story-seg-bar {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 3px;
  border-radius: 10px;
  background: var(--tw-surface-2);
  border: 1px solid var(--tw-brass-dim);
}
.story-seg-btn {
  height: 26px;
  padding: 0 10px;
  border-radius: 7px;
  border: none;
  background: transparent;
  color: var(--tw-parchment-muted);
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.14s ease, color 0.14s ease;
}
.story-seg-btn.active {
  background: var(--tw-brass-faint);
  color: var(--tw-brass-bright);
  box-shadow: inset 0 0 0 1px var(--tw-brass-dim);
}
.story-preview-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.story-preview-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.story-phases-row,
.linked-df-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.story-phases-label {
  font-size: 11px;
  font-weight: 700;
  color: var(--tw-parchment-muted);
}
.story-phase-pill {
  padding: 3px 9px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
  font-size: 11px;
  font-weight: 700;
}
.lore-card-head {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.lore-head-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.lore-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.lore-summary-pill {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
}
.lore-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.linked-df-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 26px;
  padding: 0 9px;
  border-radius: 99px;
  border: 1px solid rgba(52, 211, 153, 0.45);
  background: rgba(16, 91, 67, 0.24);
  color: var(--tw-parchment);
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
}
.lore-slip-body {
  min-width: 0;
  flex: 1;
}
.lore-slip-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.lore-kw-tag {
  font-size: 10.5px;
  color: var(--tw-brass-bright);
  opacity: 0.9;
}
.story-scroll-card p,
.muted-note {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--tw-parchment-muted);
}
.drawer-panel {
  padding: 10px;
  border-radius: 10px;
  background: var(--tw-brass-faint);
  border: 1px dashed var(--tw-brass-dim);
}
.lore-shelf {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 160px;
  overflow-y: auto;
}
.lore-slip {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border-radius: 9px;
  background: var(--tw-brass-faint);
  font-size: 12px;
}
.lore-slip small {
  display: block;
  color: var(--tw-parchment-muted);
}
@media (max-width: 880px) {
  .mode-triptych,
  .compact-strip {
    grid-template-columns: 1fr;
  }
}
</style>

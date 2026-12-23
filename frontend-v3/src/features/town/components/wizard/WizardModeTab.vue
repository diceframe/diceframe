<script setup lang="ts">
import { randomSeedCode } from '../../worldSeed'
import { STYLE_SWATCHES, hd2dTopologies } from '../../wizard/wizardConstants'
import { useWizardContext } from '../../wizard/wizardContext'
import TownIcon from '../TownIcon.vue'

const {
  store,
  activeTab,
  themeId,
  applyThemeDefaults,
  themeCardPreview,
  hd2dTopology,
  selectedMapTemplateId,
  townName,
  seed,
  atmosphereId,
  artStylePreset,
  artStyleCustomPrompt,
} = useWizardContext()
</script>

<template>
  <div v-if="activeTab === 'mode'" class="folio-stack">
    <div class="world-gallery">
      <button
        v-for="th in store.themes"
        :key="th.id"
        data-df-ui="town"
        class="world-poster-btn"
        :class="{ active: themeId === th.id }"
        @click="applyThemeDefaults(th.id)"
      >
        <img :src="themeCardPreview(th)" :alt="th.name" class="poster-thumb" />
        <div class="poster-meta">
          <strong>{{ th.name }}</strong>
          <small>{{ th.subtitle }}</small>
        </div>
      </button>
    </div>

    <!-- HD-2D Seed Terrain Topology Selector (6 Topologies — live updates left preview!) -->
    <div class="section-block">
      <span class="block-label">{{ store.copy.v4.hd2dTopologyLabel }}</span>
      <div class="chip-wrap">
        <button
          v-for="topo in hd2dTopologies"
          :key="topo"
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-brass': hd2dTopology === topo }"
          :title="store.copy.v4.hd2dTopologies[topo]?.desc"
          @click="hd2dTopology = topo"
        >
          {{ store.copy.v4.hd2dTopologies[topo]?.label || topo }}
        </button>
      </div>
    </div>

    <!-- Optional Starter Map Template Selector (built-in + player-saved templates!) -->
    <div v-if="store.mapTemplates.length > 0" class="section-block">
      <span class="block-label">{{ store.copy.v4.wizardMapTemplateLabel }}</span>
      <div class="chip-wrap">
        <button
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-brass': !selectedMapTemplateId }"
          @click="selectedMapTemplateId = ''"
        >
          {{ store.copy.v4.wizardMapTemplateNone }}
        </button>
        <button
          v-for="tpl in store.mapTemplates"
          :key="tpl.id"
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-brass': selectedMapTemplateId === tpl.id }"
          :title="(tpl.builtin && tpl.nameKey ? store.copy.v4.hd2dMapTemplates[tpl.nameKey]?.desc : tpl.description) || ''"
          @click="selectedMapTemplateId = tpl.id; hd2dTopology = tpl.topology"
        >
          {{ (tpl.builtin && tpl.nameKey ? store.copy.v4.hd2dMapTemplates[tpl.nameKey]?.label : tpl.name) || tpl.id }}
        </button>
      </div>
    </div>

    <div class="compact-strip">
      <label class="strip-field">
        <span>{{ store.copy.lobbyTownNameLabel }}</span>
        <input v-model="townName" type="text" />
      </label>
      <label class="strip-field">
        <span>{{ store.copy.lobbySeedLabel }}</span>
        <div class="inline-row">
          <input v-model="seed" type="text" />
          <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="seed = randomSeedCode()">
            <TownIcon name="dice" :size="13" />
          </button>
        </div>
      </label>
    </div>

    <!-- Real Opening Time & Weather (Directly affects Phaser weather particles & clock!) -->
    <div class="section-block">
      <span class="block-label">{{ store.copy.v4.openingAtmosphereLabel }}</span>
      <div class="chip-wrap">
        <button
          v-for="at in store.copy.v4.openingAtmospheres"
          :key="at.id"
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-brass': atmosphereId === at.id }"
          @click="atmosphereId = at.id"
        >
          {{ at.label }}
        </button>
      </div>
    </div>

    <div class="section-block">
      <span class="block-label">{{ store.copy.v4.wizardArtStyleLabel }}</span>
      <div class="style-swatch-grid">
        <button
          v-for="st in store.copy.v4.wizardArtStyles"
          :key="st.id"
          data-df-ui="town"
          class="style-swatch-btn"
          :class="{ active: artStylePreset === st.id }"
          @click="artStylePreset = st.id"
        >
          <span class="swatch-bars">
            <i v-for="(hex, idx) in (STYLE_SWATCHES[st.id] || ['#d4a656', '#6da353', '#3b82a6'])" :key="idx" :style="{ background: hex }" />
          </span>
          <span>{{ st.label }}</span>
        </button>
      </div>
      <input v-model="artStyleCustomPrompt" type="text" :placeholder="store.copy.v4.wizardCustomStylePlaceholder" />
    </div>
  </div>
</template>

<style scoped>
.folio-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.world-gallery {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.world-poster-btn {
  display: flex;
  flex-direction: column;
  padding: 0;
  overflow: hidden;
  border-radius: 12px;
  border: 2px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  text-align: left;
  cursor: pointer;
}
.world-poster-btn.active {
  border-color: var(--tw-brass-bright);
  box-shadow: 0 0 0 2px var(--tw-brass-faint);
}
.poster-thumb {
  width: 100%;
  height: 84px;
  object-fit: cover;
  display: block;
}
.poster-meta {
  padding: 7px 10px;
  display: flex;
  flex-direction: column;
}
.poster-meta strong {
  font-size: 13px;
}
.poster-meta small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
}

.custom-map-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.custom-map-badge {
  font-size: 11.5px;
  font-weight: 800;
  color: var(--tw-jade);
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

.style-swatch-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.style-swatch-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.style-swatch-btn.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.swatch-bars {
  display: inline-flex;
  gap: 2px;
}
.swatch-bars i {
  width: 7px;
  height: 12px;
  border-radius: 2px;
  display: block;
}
@media (max-width: 880px) {
  .mode-triptych,
  .world-gallery,
  .compact-strip {
    grid-template-columns: 1fr;
  }
}
</style>

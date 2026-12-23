<script setup lang="ts">
import { ruleSystems, scenarioKinds, storytellers } from '../../wizard/wizardConstants'
import { useWizardContext } from '../../wizard/wizardContext'

const {
  store,
  activeTab,
  scenarioKind,
  doomTicks,
  storyteller,
  ruleSystem,
  activeThemeObj,
  hd2dTopology,
  castList,
  customLoreEntries,
  selectedLorebooks,
  activeAtmosphere,
} = useWizardContext()
</script>

<template>
  <div v-if="activeTab === 'rules'" class="folio-stack">
    <div class="section-block">
      <span class="block-label">{{ store.copy.v4.scenarioKindLabel }}</span>
      <div class="mode-triptych">
        <button
          v-for="sk in scenarioKinds"
          :key="sk"
          data-df-ui="town"
          class="rpg-tile"
          :class="{ active: scenarioKind === sk }"
          @click="scenarioKind = sk; if (sk !== 'mystery') doomTicks = 0; if (sk === 'slice_of_life') storyteller = 'peaceful'"
        >
          <strong>{{ store.copy.v4.scenarioKinds[sk].title }}</strong>
          <small>{{ store.copy.v4.scenarioKinds[sk].desc }}</small>
        </button>
      </div>
    </div>

    <div v-if="scenarioKind === 'mystery'" class="story-scroll-card">
      <strong>{{ store.copy.v4.fateSeedExplainTitle }}</strong>
      <p>{{ store.copy.v4.fateSeedExplainBody }}</p>
    </div>

    <div class="section-block">
      <span class="block-label">{{ store.copy.v4.storytellerLabel }}</span>
      <div class="mode-triptych">
        <button
          v-for="st in storytellers"
          :key="st"
          data-df-ui="town"
          class="rpg-tile"
          :class="{ active: storyteller === st }"
          @click="storyteller = st"
        >
          <strong>{{ store.copy.v4.storytellers[st].title }}</strong>
          <small>{{ store.copy.v4.storytellers[st].desc }}</small>
        </button>
      </div>
    </div>

    <div class="section-block">
      <span class="block-label">{{ store.copy.v4.wizardRuleSystemLabel }}</span>
      <div class="mode-triptych">
        <button
          v-for="rs in ruleSystems"
          :key="rs"
          data-df-ui="town"
          class="rpg-tile"
          :class="{ active: ruleSystem === rs }"
          @click="ruleSystem = rs"
        >
          <strong>{{ store.copy.v4.wizardRuleSystems[rs].title }}</strong>
          <small>{{ store.copy.v4.wizardRuleSystems[rs].desc }}</small>
        </button>
      </div>
    </div>

    <div v-if="scenarioKind === 'mystery'" class="section-block">
      <span class="block-label">{{ store.copy.v4.wizardDoomPaceLabel }}</span>
      <div class="chip-wrap">
        <button
          v-for="pace in store.copy.v4.wizardDoomPaces"
          :key="pace.ticks"
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-brass': doomTicks === pace.ticks }"
          @click="doomTicks = pace.ticks"
        >
          {{ pace.label }}
        </button>
      </div>
    </div>

    <!-- Live Real World Manifest Summary -->
    <div class="summary-grid">
      <div class="summary-cell">
        <small>{{ store.copy.v4.worldSummaryMapLabel }}</small>
        <strong>{{ activeThemeObj?.name }} · {{ store.copy.v4.hd2dTopologies[hd2dTopology]?.label || hd2dTopology }}</strong>
      </div>
      <div class="summary-cell">
        <small>{{ store.copy.v4.worldSummaryCastLabel }}</small>
        <strong>{{ castList.length }}</strong>
      </div>
      <div class="summary-cell">
        <small>{{ store.copy.v4.worldSummaryLoreLabel }}</small>
        <strong>{{ customLoreEntries.length }} + DF({{ selectedLorebooks.length }})</strong>
      </div>
      <div class="summary-cell">
        <small>{{ store.copy.v4.worldSummaryAtmosLabel }}</small>
        <strong>{{ activeAtmosphere.label }}</strong>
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
.story-scroll-card p,
.muted-note {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--tw-parchment-muted);
}
.summary-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 10px;
}
.summary-cell {
  padding: 11px 13px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.summary-cell small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
}
.summary-cell strong {
  font-size: 14px;
}
@media (max-width: 880px) {
  .mode-triptych {
    grid-template-columns: 1fr;
  }
}
</style>

<script setup lang="ts">
import { provide } from 'vue'
import { WIZARD_CONTEXT_KEY } from '../wizard/wizardContext'
import { useNewTownWizard } from '../wizard/useNewTownWizard'
import TownIcon from './TownIcon.vue'
import WizardCastTab from './wizard/WizardCastTab.vue'
import WizardModeTab from './wizard/WizardModeTab.vue'
import WizardRulesTab from './wizard/WizardRulesTab.vue'
import WizardSkinGallery from './wizard/WizardSkinGallery.vue'
import WizardStagePanel from './wizard/WizardStagePanel.vue'
import WizardStoryTab from './wizard/WizardStoryTab.vue'

const props = defineProps<{
  initialThemeId?: string
}>()

const emit = defineEmits<{
  close: []
  created: [townId: string]
}>()

const wizard = useNewTownWizard(props, (townId) => emit('created', townId))
provide(WIZARD_CONTEXT_KEY, wizard)

const { store, activeTab, castList } = wizard
</script>

<template>
  <div class="town-overlay-backdrop" @click.self="emit('close')">
    <div class="tw-card folio-book">
      <!-- LEFT STAGE: Live World Postcard + Custom Avatar Portrait & Walking Hero Pedestal -->
      <WizardStagePanel />

      <!-- RIGHT PAGE: 4 High-Freedom Bookmarks -->
      <section class="folio-pages">
        <header class="folio-header">
          <div class="folio-title">
            <TownIcon name="sparkles" :size="18" />
            <h3>{{ store.copy.v4.wizardStudioTitle }}</h3>
          </div>
          <button data-df-ui="town" class="town-btn town-btn-sm" @click="emit('close')">
            <TownIcon name="close" :size="14" />
          </button>
        </header>

        <nav class="folio-bookmarks">
          <button data-df-ui="town" class="bookmark-tab" :class="{ active: activeTab === 'mode' }" @click="activeTab = 'mode'">
            {{ store.copy.v4.wizardTabMode }}
          </button>
          <button data-df-ui="town" class="bookmark-tab" :class="{ active: activeTab === 'cast' }" @click="activeTab = 'cast'">
            {{ store.copy.v4.wizardTabCast }} ({{ castList.length }})
          </button>
          <button data-df-ui="town" class="bookmark-tab" :class="{ active: activeTab === 'story' }" @click="activeTab = 'story'">
            {{ store.copy.v4.wizardTabStory }}
          </button>
          <button data-df-ui="town" class="bookmark-tab" :class="{ active: activeTab === 'rules' }" @click="activeTab = 'rules'">
            {{ store.copy.v4.wizardTabRules }}
          </button>
        </nav>

        <div class="folio-scroll">
          <WizardModeTab />
          <WizardCastTab />
          <WizardStoryTab />
          <WizardRulesTab />
        </div>
      </section>
    </div>

    <!-- Visual All-Skins Gallery Modal (Hover-to-Walk Live 21-Frame Picker) -->
    <WizardSkinGallery />
  </div>
</template>

<style scoped>
.folio-book {
  width: min(1080px, 96vw);
  height: min(760px, 92vh);
  display: grid;
  grid-template-columns: 356px 1fr;
  overflow: hidden;
  padding: 0;
}
.folio-pages {
  display: flex;
  flex-direction: column;
  padding: 15px 20px;
  gap: 11px;
  min-height: 0;
}
.folio-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.folio-title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.folio-title h3 {
  margin: 0;
  font-size: 18px;
}

.folio-bookmarks {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
}
.bookmark-tab {
  padding: 8px 10px;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment-muted);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.bookmark-tab.active {
  background: var(--tw-brass-faint);
  border-color: var(--tw-brass-bright);
  color: var(--tw-parchment);
  box-shadow: inset 0 -2px 0 var(--tw-brass);
}

.folio-scroll {
  flex: 1;
  overflow-y: auto;
  padding-right: 4px;
}
.folio-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
@media (max-width: 880px) {
  .folio-book {
    grid-template-columns: 1fr;
    height: 92vh;
    overflow-y: auto;
  }
  .folio-scroll {
    flex: none;
    overflow-y: visible;
    padding-right: 0;
  }
}
@media (max-width: 640px) {
  .folio-bookmarks {
    grid-template-columns: repeat(2, 1fr);
    gap: 6px;
  }
  .folio-pages {
    padding: 12px 14px;
  }
}
</style>

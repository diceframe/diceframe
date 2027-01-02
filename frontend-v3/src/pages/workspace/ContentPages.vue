<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { BookOpen, Plus, Sparkles, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import GmStyleEditor from '@/components/common/GmStyleEditor.vue'
import AdventureScriptImportModal from '@/features/adventures/AdventureScriptImportModal.vue'
import AdventureVisualModal from './AdventureVisualModal.vue'
import ContentAdventuresGrid from './ContentAdventuresGrid.vue'
import ContentFilterBar from './ContentFilterBar.vue'
import ContentLibraryHub from './ContentLibraryHub.vue'
import ContentRulesGallery from './ContentRulesGallery.vue'
import ContentWorldsGrid from './ContentWorldsGrid.vue'
import RuleAiStudioModal from './RuleAiStudioModal.vue'
import RuleVisualModal from './RuleVisualModal.vue'
import type { RuleSummary } from '@/api/types'
import { useContentPages } from './useContentPages'
import { usePageRefresh } from '@/composables'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ mode: 'library' | 'worlds' | 'rules' | 'adventures' }>()
const router = useRouter()
const { t } = useAppLocale()

const advImportInput = ref<HTMLInputElement | null>(null)
const aiRuleModalOpen = ref(false)
const aiRefiningRule = ref<RuleSummary | null>(null)

function openAiRuleStudio(rule: RuleSummary | null = null) {
  aiRefiningRule.value = rule
  aiRuleModalOpen.value = true
}

const {
  worlds,
  rules,
  gameplays,
  adventures,
  modules,
  lorebooks,
  loading,
  loaded,
  loadError,
  saving,
  search,
  langFilter,
  libraryTab,
  rulesSubTab,
  worldModalOpen,
  worldDraft,
  advModalOpen,
  editingAdventure,
  advScriptImportOpen,
  ruleModalOpen,
  editingRule,
  filteredWorlds,
  filteredRules,
  filteredAdventures,
  filteredModules,
  load,
  openWorldModal,
  saveWorld,
  cloneWorld,
  deleteWorld,
  openAdvModal,
  copyAdv,
  exportAdv,
  deleteAdv,
  handleImportAdventure,
  launchWithAdventure,
  launchWithWorld,
  openRuleModal,
  deleteRule,
} = useContentPages(() => props.mode)

function startGameplay(gp: Record<string, unknown>) {
  void router.push({ name: 'create', query: gp.mode_id === 'gal' ? { mode: 'gal' } : gp.mode_id === 'adventure' ? { mode: 'adventure' } : {} })
}
const adventureHeaderMoreItems = computed<DfMoreMenuItem[]>(() => [
  { id: 'guide-import', label: t('modImportGuideEntry'), icon: Sparkles, onSelect: () => { void router.push('/modules/import') } },
  { id: 'script-import', label: t('advScriptImportTitle'), icon: BookOpen, onSelect: () => { advScriptImportOpen.value = true } },
  { id: 'file-import', label: t('importAdventure'), icon: Upload, onSelect: () => { advImportInput.value?.click() } },
])
usePageRefresh(load)
</script>

<template>
  <DfPageShell
    :eyebrow="props.mode === 'worlds' ? 'WORLD CHRONICLE' : props.mode === 'rules' ? 'RULESETS' : props.mode === 'adventures' ? 'ADVENTURES' : 'SANCTUARY LIBRARY'"
    :title="props.mode === 'worlds' ? t('worldsTitle') : props.mode === 'rules' ? t('navRules') : props.mode === 'adventures' ? t('adventuresLibrary') : t('contentLibrary')"
  >
    <input ref="advImportInput" type="file" accept=".json,.zip,application/json,application/zip" class="hidden" @change="handleImportAdventure" />

    <template #actions>
      <template v-if="props.mode === 'worlds'">
        <DfButton size="sm" variant="primary" @click="openWorldModal()"><Plus class="h-4 w-4" /><span>{{ t('worldsTitle') }}</span></DfButton>
      </template>
      <template v-else-if="props.mode === 'adventures'">
        <DfButton size="sm" variant="primary" @click="openAdvModal()"><Plus class="h-4 w-4" /><span>{{ t('createAdventure') }}</span></DfButton>
        <DfMoreMenu :items="adventureHeaderMoreItems" size="sm" width="w-48" :busy="loading" />
      </template>
      <template v-else-if="props.mode === 'library'">
        <DfButton size="sm" variant="outline" @click="router.push('/modules/import')"><Sparkles class="h-4 w-4" /><span>{{ t('modImportGuideEntry') }}</span></DfButton>
      </template>
      <template v-else-if="props.mode === 'rules'">
        <DfButton size="sm" variant="primary" data-testid="rules-open-ai-studio" @click="openAiRuleStudio(null)"><Sparkles class="h-4 w-4" /><span>{{ t('ruleAiStudioBtn') }}</span></DfButton>
        <DfButton size="sm" variant="outline" @click="openRuleModal()"><Plus class="h-4 w-4" /><span>{{ t('createCustomRule') }}</span></DfButton>
      </template>
    </template>

    <ContentFilterBar
      v-model:library-tab="libraryTab"
      v-model:rules-sub-tab="rulesSubTab"
      v-model:search="search"
      v-model:lang-filter="langFilter"
      :mode="props.mode"
      :rules-count="rules.length"
      :gameplays-count="gameplays.length"
    />

    <DfLoadingState :loading="loading" :loaded="loaded" :error="loadError" variant="cards" :count="6" @retry="load">
      <ContentLibraryHub
        v-if="props.mode === 'library'"
        :library-tab="libraryTab"
        :worlds="worlds"
        :adventures="adventures"
        :modules="modules"
        :lorebooks="lorebooks"
        :filtered-adventures="filteredAdventures"
        :filtered-worlds="filteredWorlds"
        :filtered-modules="filteredModules"
        @launch-adventure="launchWithAdventure"
        @launch-world="launchWithWorld"
      />

      <ContentWorldsGrid
        v-else-if="props.mode === 'worlds'"
        :worlds="filteredWorlds"
        @edit="openWorldModal"
        @clone="cloneWorld"
        @remove="deleteWorld"
        @launch="launchWithWorld"
      />

      <ContentAdventuresGrid
        v-else-if="props.mode === 'adventures'"
        :adventures="filteredAdventures"
        :loading="loading"
        @launch="launchWithAdventure"
        @edit="openAdvModal"
        @copy="copyAdv"
        @download="exportAdv"
        @remove="deleteAdv"
      />

      <ContentRulesGallery
        v-else
        :filtered-rules="filteredRules"
        :gameplays="gameplays"
        :rules-sub-tab="rulesSubTab"
        @edit="openRuleModal"
        @ai-refine="openAiRuleStudio"
        @remove="deleteRule"
        @start-gameplay="startGameplay"
      />
    </DfLoadingState>

    <!-- World Definition Modal -->
    <DfModal :open="worldModalOpen" :title="t('worldsTitle')" width="max-w-xl" @close="worldModalOpen = false">
      <div class="space-y-3 text-xs">
        <div class="space-y-1"><label>{{ t('worldName') }}</label><DfInput v-model="worldDraft.name" /></div>
        <div class="space-y-1"><label>{{ t('description') }}</label><textarea v-model="worldDraft.description" rows="4" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" /></div>
        <div class="space-y-1"><label>{{ t('worldFieldStarterScene') }}</label><DfInput v-model="worldDraft.starter_scene" /></div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3 space-y-2">
          <strong class="block text-xs font-semibold text-[var(--accent-strong)]">{{ t('worldFieldGmStyle') }}</strong>
          <GmStyleEditor v-model="worldDraft.gm_style" id-prefix="world-gm-style" />
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="worldModalOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" :disabled="!worldDraft.name.trim()" @click="saveWorld">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <AdventureVisualModal :open="advModalOpen" :adventure="editingAdventure" @close="advModalOpen = false" @saved="load" />
    <RuleVisualModal :open="ruleModalOpen" :rule="editingRule" :all-rules="rules" @close="ruleModalOpen = false" @saved="load" />
    <RuleAiStudioModal :open="aiRuleModalOpen" :all-rules="rules" :initial-rule="aiRefiningRule" @close="aiRuleModalOpen = false" @saved="load" />
    <AdventureScriptImportModal v-model:open="advScriptImportOpen" @committed="load" />
  </DfPageShell>
</template>

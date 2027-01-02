<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { AlertTriangle, ArrowLeft, ArrowRight, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import CreateCardReviewModal from './CreateCardReviewModal.vue'
import CreateLaunchSuccessModal from './CreateLaunchSuccessModal.vue'
import CreatePartyStep from './CreatePartyStep.vue'
import CreatePrefsStep from './CreatePrefsStep.vue'
import CreateStep1World from './CreateStep1World.vue'
import CreateWizardRail from './CreateWizardRail.vue'
import RuleAiStudioModal from '@/pages/workspace/RuleAiStudioModal.vue'
import { catalogApi } from '@/api/endpoints'
import QuickStarterCards from '@/features/create/QuickStarterCards.vue'
import {
  applyLaunchPresetIntent,
  resolveLaunchPresetAgainstCatalog,
  validateLaunchPresetIntent,
  type LaunchPresetIntent,
} from '@/features/create/launchPresets'
import { useCreatePersistence } from '@/features/create/useCreatePersistence'
import { useBotAdapterStatus } from '@/composables/useBotAdapterStatus'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { useCreatePageGuide } from './useCreatePageGuide'
import { useCreateWizardState } from './useCreateWizardState'
import { useCreateWizardDraft } from './useCreateWizardDraft'
import { useCreateSeats } from './useCreateSeats'
import { useCreateCatalog } from './useCreateCatalog'
import { useCreateLaunch } from './useCreateLaunch'

const router = useRouter()
const { t } = useAppLocale()
const settingsStore = useSettingsStore()
const toast = useToastStore()
const { installed: botAdapterInstalled, ready: botAdapterReady, name: botAdapterName } = useBotAdapterStatus()
useCreatePageGuide()

const persistence = useCreatePersistence()
const state = useCreateWizardState()
const seats = useCreateSeats(state, { createGame: () => launch.createGame() })
const draft = useCreateWizardDraft(state, {
  syncPartyControls: seats.syncPartyControls,
  scheduleDraftSave: persistence.scheduleDraftSave,
})
const catalog = useCreateCatalog(state, {
  discoverRuleBuilderCached: persistence.discoverRuleBuilderCached,
  loadWorldLorebooksCached: persistence.loadWorldLorebooksCached,
  invalidateWorldLorebooks: persistence.invalidateWorldLorebooks,
  applyGameDefaultsFromSettings: draft.applyGameDefaultsFromSettings,
  autoFill: draft.wizardDraftGuard.autoFill,
})
const launch = useCreateLaunch(state, {
  buildPlayersPayload: seats.buildPlayersPayload,
  discoverRuleBuilderCached: persistence.discoverRuleBuilderCached,
  allowLeave: draft.wizardDraftGuard.allowLeave,
})

const {
  step, launchMode, rules, worlds, loading, loadError, catalogueReady, hasSavedDraft, starterOpen,
  showStarterSection, creating, craftingWorld, craftingRule, selectedRuleId, selectedRule, lorebookPolicy,
  selectedLorebookIds, excludedDefaultLorebookIds, aiSeed, seedCode, creatingFromSeed, soloMode, playerRollMode,
  openRoom, roomPassword, party, importEmbeddedLore, ruleBuilder, difficulty, narrativePerspective,
  storyMode, advancementMode, advancementAuthority, gmStyleFollowWorld, gmTone, gmVerbosity, gmPace,
  gmCustomInstructions, coverFileName, coverPreview, mapBackgroundChoice, mapBackgroundFile, mapBackgroundFileName,
  bindQqGroup, launchSuccessModal, reviewModal, partyStepRef, requiresAuthoritativeRule, isGalRule, isDicelessRule,
  supportsAdvancement, adventureCatalogue, adventureSelectedKey, selectedAdventure, adventureIssue,
  adventureLoading, activeWorldName, activeWorldDesc, activeWorldId, hasWorldDefaultLore, aiConfigured,
  displayedLorebooks, canAdvanceStep1, loreSummaryLabel, reviewSeat, activeRuleDisplayName,
  generatedWorldPreview, adventureWorldId, gameLanguage, cards, requestedModuleIds, creationPreview,
} = state
const activeRulesetRuntimeId = computed(() => String(selectedRule.value?.ruleset_runtime?.id || ''))
const {
  updateSeat, refreshCardsList, addSeat, removeSeat, cycleSeatControl, openReviewForSeat, applyCardToSeat,
  onReviewConvert, onReviewKeep, onReviewOpenBuilder, handleImportStCard,
} = seats
const { restoreDraft } = draft
const {
  switchLaunchMode, selectWorldTemplate, handleSelectAdventure, toggleLorebook, excludeDefaultLorebook,
  aiCraftWorld, loadOptions,
} = catalog
const {
  navigateBack, handleCoverPick, handleMapBackgroundPick, confirmLaunchSuccessModal, createFromSeed,
  createGame, goNextStep,
} = launch

const aiRuleStudioOpen = ref(false)
function handleApplyStarterIntent(rawIntent: LaunchPresetIntent) {
  const validated = validateLaunchPresetIntent(rawIntent)
  if (!validated.ok) {
    toast.error(t('quickStarterSourceMissing'))
    return
  }
  const resolved = resolveLaunchPresetAgainstCatalog(validated.intent, {
    worlds: worlds.value,
    rules: rules.value,
    adventures: adventureCatalogue.value,
  })
  if (!resolved.ok) {
    toast.error(t('quickStarterSourceMissing'))
    return
  }
  applyLaunchPresetIntent(validated.intent, {
    worldName: resolved.world ? String(resolved.world.name || resolved.world.world_name || resolved.world.world_id || resolved.world.id || '') : undefined,
    worldDesc: resolved.world ? String(resolved.world.description || '') : undefined,
    launchMode,
    selectedRuleId,
    selectedWorldId: state.selectedWorldId,
    templateWorldName: state.templateWorldName,
    templateWorldDesc: state.templateWorldDesc,
    lorebookPolicy,
    difficulty,
    narrativePerspective,
    storyMode,
    party,
    onIntentApplied: () => {
      starterOpen.value = false
      hasSavedDraft.value = true
      step.value = 1
      creationPreview.clearBuilderContext()
      void creationPreview.runPreview()
    },
  })
}
async function onCreateAiRuleSaved(ruleId: string) {
  try {
    const res = await catalogApi.rules(gameLanguage.value)
    rules.value = res.rules || []
  } catch { /* keep existing list */ }
  if (ruleId) selectedRuleId.value = ruleId
}

onMounted(() => { restoreDraft(); void loadOptions() })
</script>

<template>
  <DfPageShell eyebrow="NEW CAMPAIGN" :title="t('createNewGame')" :subtitle="t('createGameSubtitle')">
    <template #leading>
      <DfButton size="icon" variant="outline" :title="t('back')" :aria-label="t('back')" @click="navigateBack"><ArrowLeft class="h-4 w-4" /></DfButton>
    </template>

    <div v-if="settingsStore.loaded && !aiConfigured" class="rounded-2xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
      <span class="inline-flex items-center gap-2 text-[var(--warning)] font-medium"><AlertTriangle class="h-4 w-4 shrink-0" /><span>{{ t('quickAiSetupSubtitle') }}</span></span>
      <DfButton size="xs" variant="primary" @click="router.push('/settings')">{{ t('quickAiSetup') }}</DfButton>
    </div>

    <DfLoadingState :loading="loading" :loaded="catalogueReady" :error="loadError" variant="split" @retry="loadOptions">
      <QuickStarterCards
        v-if="showStarterSection && settingsStore.loaded && aiConfigured && worlds.length && rules.length"
        :worlds="worlds"
        :rules="rules"
        show-custom-link
        intent-only
        @open-custom="starterOpen = false; hasSavedDraft = true"
        @apply-intent="handleApplyStarterIntent"
      />
      <div v-else-if="settingsStore.loaded && aiConfigured && worlds.length && rules.length" class="flex justify-end">
        <DfButton size="xs" variant="ghost" @click="starterOpen = true"><Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" /><span>{{ t('quickStarterShowBtn') }}</span></DfButton>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-[248px_minmax(0,1fr)] gap-5 items-start">
        <CreateWizardRail
          :step="step" :launch-mode="launchMode" :seed-code="seedCode"
          :active-world-name="activeWorldName" :active-rule-display-name="activeRuleDisplayName" :lore-summary-label="loreSummaryLabel"
          :solo-mode="soloMode" :party-count="party.length" :creating="creating || creatingFromSeed" :can-launch="canAdvanceStep1"
          @select-step="$event === 1 || canAdvanceStep1 ? (step = $event) : goNextStep()" @launch="createGame"
        />

        <section class="df-glass-panel rounded-2xl p-5 md:p-6 space-y-6">
          <div
            v-if="step !== 1 && creationPreview.staleDiffs.value.length"
            class="rounded-xl border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)] p-3.5 text-xs text-[var(--danger)] flex flex-wrap items-start justify-between gap-3"
            role="alert"
            data-testid="create-stale-diffs-banner"
          >
            <div class="space-y-1 min-w-0">
              <div class="font-semibold flex items-center gap-1.5">
                <AlertTriangle class="h-4 w-4 shrink-0" />
                <span>{{ t('createPreviewStaleCreateFailed') }}</span>
              </div>
              <ul class="list-disc pl-5 space-y-0.5">
                <li v-for="(diff, idx) in creationPreview.staleDiffs.value" :key="`${diff.change}-${idx}`">
                  {{ diff.id ? `${diff.id}: ` : '' }}{{ diff.change }}
                </li>
              </ul>
            </div>
            <DfButton size="xs" variant="outline" @click="step = 1; void creationPreview.runPreview()">
              {{ t('createPreviewGoStep1Btn') }}
            </DfButton>
          </div>

          <CreateStep1World
            v-if="step === 1"
            :launch-mode="launchMode" :seed-code="seedCode" :creating-from-seed="creatingFromSeed"
            :worlds="worlds" :selected-world-id="activeWorldId" :has-world-default-lore="hasWorldDefaultLore"
            :rules="rules" :selected-rule-id="selectedRuleId" :displayed-lorebooks="displayedLorebooks"
            :selected-lorebook-ids="selectedLorebookIds" :excluded-default-lorebook-ids="excludedDefaultLorebookIds"
            :lorebook-policy="lorebookPolicy" :active-world-name="activeWorldName" :active-world-desc="activeWorldDesc"
            :ai-seed="aiSeed" :crafting-world="craftingWorld" :crafting-rule="craftingRule" :generated-world-preview="generatedWorldPreview"
            :adventure-catalogue="adventureCatalogue" :adventure-selected-key="adventureSelectedKey"
            :selected-adventure="selectedAdventure" :adventure-issue="adventureIssue" :adventure-loading="adventureLoading"
            :requested-module-ids="requestedModuleIds"
            :creation-preview="creationPreview"
            @switch-mode="switchLaunchMode"
            @update:seed-code="seedCode = $event"
            @create-from-seed="createFromSeed"
            @select-world="selectWorldTemplate"
            @update:ai-seed="aiSeed = $event"
            @ai-craft-world="aiCraftWorld"
            @ai-craft-rule="aiRuleStudioOpen = true"
            @select-adventure="handleSelectAdventure"
            @select-rule="selectedRuleId = $event"
            @apply-recommended-world="adventureWorldId = $event; lorebookPolicy = $event ? 'world_default' : 'blank'"
            @update:active-world-name="activeWorldName = $event"
            @update:active-world-desc="activeWorldDesc = $event"
            @update:lorebook-policy="lorebookPolicy = $event"
            @toggle-lorebook="toggleLorebook"
            @exclude-default-lorebook="excludeDefaultLorebook"
            @restore-default-lorebooks="excludedDefaultLorebookIds = []"
          />

          <CreatePartyStep
            v-else-if="step === 2"
            ref="partyStepRef"
            :party="party" :cards="cards" :rule-builder="ruleBuilder" :solo-mode="soloMode" :open-room="openRoom"
            :room-password="roomPassword" :is-gal-rule="isGalRule" :active-rule-id="selectedRuleId"
            :active-ruleset-runtime-id="activeRulesetRuntimeId"
            :builder-context-id="creationPreview.builderContextId.value"
            :ensure-builder-context="creationPreview.openBuilderContext"
            :game-language="gameLanguage" :import-embedded-lore="importEmbeddedLore"
            :ai-providers="settingsStore.config.ai_providers || []"
            @update:solo-mode="soloMode = $event" @update:open-room="openRoom = $event"
            @update:room-password="roomPassword = $event" @update:import-embedded-lore="importEmbeddedLore = $event"
            @add-seat="addSeat" @remove-seat="removeSeat" @cycle-control="cycleSeatControl"
            @apply-card="applyCardToSeat" @update-seat="updateSeat" @refresh-cards="refreshCardsList"
            @review-seat="openReviewForSeat($event, false)" @import-st="handleImportStCard"
            @context-stale="creationPreview.handleBuilderContextFailure"
          />

          <CreatePrefsStep
            v-else
            v-model:player-roll-mode="playerRollMode"
            :show-player-roll="soloMode && launchMode !== 'seed' && !isDicelessRule"
            :has-ai="party.some(seat => seat.control === 'ai')"
            :adventure-content-locale="launchMode === 'adventure' ? selectedAdventure?.content_locale : undefined"
            :adventure-supported-locales="launchMode === 'adventure' ? selectedAdventure?.supported_locales : undefined"
            :game-language="gameLanguage" :difficulty="difficulty" :narrative-perspective="narrativePerspective" :story-mode="storyMode"
            :supports-advancement="supportsAdvancement" :advancement-mode="advancementMode" :advancement-authority="advancementAuthority"
            :gm-style-follow-world="gmStyleFollowWorld" :gm-tone="gmTone" :gm-verbosity="gmVerbosity" :gm-pace="gmPace"
            :gm-custom-instructions="gmCustomInstructions" :cover-file-name="coverFileName" :cover-preview="coverPreview"
            :map-background-choice="mapBackgroundChoice" :map-background-file-name="mapBackgroundFileName" :is-seed-mode="launchMode === 'seed'"
            :bind-qq-group="bindQqGroup" :bot-adapter-installed="botAdapterInstalled" :bot-adapter-ready="botAdapterReady" :bot-adapter-name="botAdapterName"
            @update:bind-qq-group="bindQqGroup = $event"
            @update:game-language="gameLanguage = $event" @update:difficulty="difficulty = $event"
            @update:narrative-perspective="narrativePerspective = $event" @update:story-mode="storyMode = $event"
            @update:advancement-mode="advancementMode = $event" @update:advancement-authority="advancementAuthority = $event"
            @update:gm-style-follow-world="gmStyleFollowWorld = $event" @update:gm-tone="gmTone = $event"
            @update:gm-verbosity="gmVerbosity = $event" @update:gm-pace="gmPace = $event"
            @update:gm-custom-instructions="gmCustomInstructions = $event" @update:map-background-choice="mapBackgroundChoice = $event"
            @pick-cover="handleCoverPick" @pick-map-background="handleMapBackgroundPick"
            @clear-map-background="mapBackgroundFile = null; mapBackgroundFileName = ''"
          />

          <footer class="sticky bottom-0 z-10 bg-[var(--bg-canvas)]/95 backdrop-blur-md pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2.5 -mx-4 px-4 sm:static sm:mx-0 sm:px-0 sm:bg-transparent sm:backdrop-blur-none sm:pb-0 sm:pt-4 flex items-center justify-between border-t border-[var(--border-subtle)]">
            <DfButton v-if="step > 1" variant="outline" @click="step = (step - 1) as 1 | 2 | 3"><ArrowLeft class="h-4 w-4" /><span>{{ t('previous') }}</span></DfButton>
            <DfButton v-else variant="ghost" @click="navigateBack">{{ t('cancel') }}</DfButton>
            <div class="flex items-center gap-2">
              <DfButton v-if="step < 3" variant="primary" :disabled="step === 1 && !canAdvanceStep1" @click="goNextStep"><span>{{ t('next') }}</span><ArrowRight class="h-4 w-4" /></DfButton>
              <DfButton v-else variant="primary" size="lg" :loading="creating || creatingFromSeed" :disabled="!canAdvanceStep1" @click="createGame"><Sparkles class="h-4 w-4" /><span>{{ t('startAdventure') }}</span></DfButton>
            </div>
          </footer>
        </section>
      </div>
    </DfLoadingState>

    <CreateLaunchSuccessModal :open="launchSuccessModal.open" :password="launchSuccessModal.password" :game-key="launchSuccessModal.gameKey" :bind-qq-group="bindQqGroup" @confirm="confirmLaunchSuccessModal" />
    <CreateCardReviewModal
      :open="reviewModal.open"
      :character-name="reviewSeat?.character_name || ''"
      :source-rule-name="reviewModal.sourceRuleName"
      :target-rule-name="activeRuleDisplayName"
      :presets="ruleBuilder.quickPresets"
      :initial-preset-id="reviewSeat?.preset_id"
      :require-authoritative="requiresAuthoritativeRule"
      @convert="onReviewConvert"
      @keep="onReviewKeep"
      @open-builder="onReviewOpenBuilder"
      @cancel="reviewModal.open = false"
    />
    <RuleAiStudioModal
      :open="aiRuleStudioOpen"
      :all-rules="rules"
      :initial-source-rule-id="selectedRuleId"
      :initial-prompt="aiSeed || activeWorldDesc || activeWorldName"
      @close="aiRuleStudioOpen = false"
      @saved="onCreateAiRuleSaved"
    />
  </DfPageShell>
</template>

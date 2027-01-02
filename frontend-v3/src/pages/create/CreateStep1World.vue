<script setup lang="ts">
import { ref } from 'vue'
import { RouterLink } from 'vue-router'
import { BookOpen, ChevronDown, ChevronUp, Compass, ExternalLink, KeyRound, ScrollText, Sparkles, Wand2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import CreateAdventureSection from './CreateAdventureSection.vue'
import CreatePreviewPanel from '@/features/create/CreatePreviewPanel.vue'
import { CREATE_SECTION_PANEL_CLASS } from './createSectionPanel'
import CreateCatalogPickers, { type LorebookPolicy } from './CreateCatalogPickers.vue'
import type { GeneratedWorldLoreEntry } from '@/api/modules/generation'
import type { LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import type { AdventureIssueKey, AdventureSummary } from '@/features/create/adventureSelection'
import type { CreationPreviewController } from '@/features/create/useCreationPreview'
import { useAppLocale } from '@/lib/i18n'

export type LaunchMode = 'template' | 'custom' | 'adventure' | 'seed'

export interface GeneratedWorldPreview {
  worldId: string
  worldName: string
  description: string
  worldSetting: string
  starterScene: string
  lorebookCount: number
  entries: GeneratedWorldLoreEntry[]
}

defineProps<{
  launchMode: LaunchMode
  seedCode: string
  creatingFromSeed: boolean
  worlds: WorldSummary[]
  selectedWorldId: string
  rules: RuleSummary[]
  selectedRuleId: string
  displayedLorebooks: LorebookCard[]
  selectedLorebookIds: string[]
  excludedDefaultLorebookIds: string[]
  hasWorldDefaultLore?: boolean
  lorebookPolicy: LorebookPolicy
  activeWorldName: string
  activeWorldDesc: string
  aiSeed: string
  craftingWorld: boolean
  craftingRule: boolean
  generatedWorldPreview?: GeneratedWorldPreview | null
  adventureCatalogue: AdventureSummary[]
  adventureSelectedKey: string
  selectedAdventure?: AdventureSummary
  adventureIssue: AdventureIssueKey
  adventureLoading: boolean
  requestedModuleIds?: string[]
  creationPreview?: CreationPreviewController
}>()

const emit = defineEmits<{
  'switch-mode': [mode: LaunchMode]
  'update:seedCode': [val: string]
  'create-from-seed': []
  'select-world': [world: WorldSummary]
  'update:aiSeed': [val: string]
  'ai-craft-world': []
  'ai-craft-rule': []
  'select-adventure': [key: string]
  'select-rule': [ruleId: string]
  'apply-recommended-world': [worldId: string]
  'update:activeWorldName': [val: string]
  'update:activeWorldDesc': [val: string]
  'update:lorebookPolicy': [policy: LorebookPolicy]
  'toggle-lorebook': [bookId: string]
  'exclude-default-lorebook': [bookId: string]
  'restore-default-lorebooks': []
}>()

const { t } = useAppLocale()
const aiAssistOpen = ref(true)
const sectionPanelClass = CREATE_SECTION_PANEL_CLASS
</script>

<template>
  <div class="space-y-4">
    <div class="space-y-2">
      <div class="grid grid-cols-2 sm:grid-cols-4 gap-2" data-guide-target="create-mode-tabs">
        <button
          v-for="m in ([
            { id: 'template' as const, label: t('launchModeTemplate'), icon: Compass },
            { id: 'custom' as const, label: t('launchModeCustom'), icon: Sparkles },
            { id: 'adventure' as const, label: t('launchModeAdventure'), icon: ScrollText },
            { id: 'seed' as const, label: t('launchModeSeed'), icon: KeyRound },
          ])"
          :key="m.id"
          type="button"
          class="h-10 px-3 rounded-xl border text-xs font-semibold inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
          :class="launchMode === m.id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
          @click="emit('switch-mode', m.id)"
        >
          <component :is="m.icon" class="h-3.5 w-3.5 shrink-0" /><span class="truncate">{{ m.label }}</span>
        </button>
      </div>
    </div>

    <div v-if="launchMode === 'seed'" :class="[sectionPanelClass, 'space-y-3']">
      <h3 class="text-sm font-bold text-[var(--text-primary)]">{{ t('seedLaunchTitle') }}</h3>
      <p class="text-xs text-[var(--text-muted)]">{{ t('seedLaunchHint') }}</p>
      <div class="flex flex-col sm:flex-row gap-2">
        <DfInput :model-value="seedCode" :placeholder="t('seedCodePlaceholder')" class="flex-1" @update:model-value="emit('update:seedCode', String($event))" @keydown.enter.prevent="emit('create-from-seed')" />
        <DfButton size="md" variant="primary" :loading="creatingFromSeed" :disabled="!seedCode.trim()" @click="emit('create-from-seed')">
          <Sparkles class="h-4 w-4" /><span>{{ t('startAdventure') }}</span>
        </DfButton>
      </div>
    </div>

    <template v-else>
      <div v-if="launchMode === 'template'" :class="sectionPanelClass">
        <CreateCatalogPickers section="worlds" :worlds="worlds" :selected-world-id="selectedWorldId" @select-world="emit('select-world', $event)" />
      </div>

      <div v-else-if="launchMode === 'custom'" class="space-y-3">
        <div class="rounded-xl border border-[var(--accent-border)]/70 bg-[var(--accent-soft)]/30 p-3.5 space-y-2.5">
          <button type="button" class="w-full flex items-center justify-between gap-2 text-xs font-semibold text-[var(--accent-strong)] cursor-pointer" @click="aiAssistOpen = !aiAssistOpen">
            <span class="inline-flex items-center gap-1.5"><Wand2 class="h-3.5 w-3.5" /><span>{{ t('aiAssistToggle') }}</span></span>
            <ChevronUp v-if="aiAssistOpen" class="h-4 w-4" /><ChevronDown v-else class="h-4 w-4" />
          </button>
          <template v-if="aiAssistOpen">
            <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('aiAssistHint') }}</p>
            <div class="flex flex-col sm:flex-row gap-2">
              <DfInput :model-value="aiSeed" :placeholder="t('openingPromptPlaceholder')" class="flex-1" @update:model-value="emit('update:aiSeed', String($event))" @keydown.enter.prevent="emit('ai-craft-world')" />
              <DfButton size="sm" variant="primary" :loading="craftingWorld" @click="emit('ai-craft-world')">
                <Sparkles class="h-3.5 w-3.5" /><span>{{ t('aiGenerateWorld') }}</span>
              </DfButton>
              <DfButton size="sm" variant="outline" :loading="craftingRule" @click="emit('ai-craft-rule')">
                <Sparkles class="h-3.5 w-3.5" /><span>{{ t('aiGenerateRule') }}</span>
              </DfButton>
            </div>
          </template>
        </div>

        <!-- Structured Preview of AI-Generated World Setting, Starter Scene & Starter Lorebook -->
        <div v-if="generatedWorldPreview" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-4 space-y-3 text-xs">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="inline-flex items-center gap-2 font-semibold text-[var(--accent-strong)]">
              <Sparkles class="h-3.5 w-3.5" />
              <span>{{ t('aiWorldGeneratedSummary', { name: generatedWorldPreview.worldName }) }}</span>
            </div>
            <RouterLink
              v-if="generatedWorldPreview.worldId"
              :to="{ name: 'lorebook', query: { world: generatedWorldPreview.worldId } }"
              class="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--accent-strong)] hover:underline"
            >
              <BookOpen class="h-3 w-3" />
              <span>{{ t('aiWorldEditLorebook') }} ({{ generatedWorldPreview.lorebookCount }})</span>
              <ExternalLink class="h-3 w-3" />
            </RouterLink>
          </div>
          <p v-if="generatedWorldPreview.worldSetting" class="text-[var(--text-secondary)] leading-relaxed whitespace-pre-wrap">
            {{ generatedWorldPreview.worldSetting }}
          </p>
          <div v-if="generatedWorldPreview.starterScene" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 p-2.5 space-y-1">
            <strong class="text-[11px] text-[var(--text-muted)]">{{ t('aiWorldStarterSceneLabel') }}</strong>
            <p class="text-[var(--text-primary)] leading-relaxed whitespace-pre-wrap">{{ generatedWorldPreview.starterScene }}</p>
          </div>
          <div v-if="generatedWorldPreview.entries.length" class="space-y-1.5">
            <strong class="text-[11px] text-[var(--text-muted)]">{{ t('lorebook') }} ({{ generatedWorldPreview.entries.length }})</strong>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <div
                v-for="(entry, eIdx) in generatedWorldPreview.entries"
                :key="entry.id || eIdx"
                class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 p-2.5 space-y-1"
              >
                <div class="flex items-center justify-between gap-1.5">
                  <strong class="text-[var(--text-primary)] truncate">{{ entry.name || entry.id }}</strong>
                  <span v-if="entry.type" class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10px] font-mono text-[var(--accent-strong)] shrink-0">{{ entry.type }}</span>
                </div>
                <p v-if="entry.content" class="text-[11px] text-[var(--text-muted)] line-clamp-2 leading-relaxed">{{ entry.content }}</p>
              </div>
            </div>
          </div>
        </div>
      </div>

      <CreateAdventureSection
        v-else-if="launchMode === 'adventure'"
        :class="sectionPanelClass"
        :catalogue="adventureCatalogue"
        :selected-key="adventureSelectedKey"
        :selected-adventure="selectedAdventure"
        :selected-rule-id="selectedRuleId"
        :selected-world-id="selectedWorldId"
        :creation-preview="creationPreview"
        :rules="rules"
        :worlds="worlds"
        :issue="adventureIssue"
        :loading="adventureLoading"
        @select-adventure="emit('select-adventure', $event)"
        @apply-compatible-rule="emit('select-rule', $event)"
        @apply-recommended-world="emit('apply-recommended-world', $event)"
        @switch-free="emit('switch-mode', 'template')"
      />

      <div :class="[sectionPanelClass, 'space-y-3']" data-guide-target="create-world-fields">
        <div class="space-y-1.5">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('adventureName') }}</label>
          <DfInput :model-value="activeWorldName" :placeholder="t('worldNamePlaceholder')" @update:model-value="emit('update:activeWorldName', String($event))" />
        </div>
        <div class="space-y-1.5">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('openingPrompt') }}</label>
          <textarea
            :value="activeWorldDesc"
            rows="3"
            :placeholder="t('openingPromptPlaceholder')"
            class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
            @input="emit('update:activeWorldDesc', ($event.target as HTMLTextAreaElement).value)"
          />
        </div>
      </div>

      <div :class="sectionPanelClass" data-guide-target="create-rules">
        <CreateCatalogPickers section="rules" :rules="rules" :selected-rule-id="selectedRuleId" @select-rule="emit('select-rule', $event)" />
      </div>

      <CreatePreviewPanel
        v-if="creationPreview && selectedRuleId && launchMode !== 'adventure' && (requestedModuleIds?.length || 0) > 0"
        :support-status="creationPreview.supportStatus.value"
        :loading="creationPreview.loading.value"
        :preview="creationPreview.preview.value"
        :error-message="creationPreview.errorMessage.value"
        :can-confirm="creationPreview.canConfirm.value"
        :is-confirmed="creationPreview.isConfirmed.value"
        :needs-reconfirm="creationPreview.needsReconfirm.value"
        :explicit-create-ready="creationPreview.serverExplicitCreateEnabled.value"
        :stale-diffs="creationPreview.staleDiffs.value"
        @run-preview="creationPreview.runPreview"
        @confirm="creationPreview.confirmPreview"
      />

      <div :class="sectionPanelClass" data-guide-target="create-lorebooks">
        <CreateCatalogPickers
          section="lorebooks"
          :worlds="worlds"
          :lorebooks="displayedLorebooks"
          :selected-lorebook-ids="selectedLorebookIds"
          :excluded-default-lorebook-ids="excludedDefaultLorebookIds"
          :selected-world-id="selectedWorldId"
          :has-world-default-lore="Boolean(hasWorldDefaultLore)"
          :lorebook-policy="lorebookPolicy"
          @update:lorebook-policy="emit('update:lorebookPolicy', $event)"
          @toggle-lorebook="emit('toggle-lorebook', $event)"
          @exclude-default-lorebook="emit('exclude-default-lorebook', $event)"
          @restore-default-lorebooks="emit('restore-default-lorebooks')"
        />
      </div>
    </template>
  </div>
</template>

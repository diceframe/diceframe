<script setup lang="ts">
import { ref } from 'vue'
import { ChevronDown, ChevronUp, Compass, KeyRound, ScrollText, Sparkles, Wand2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import CreateAdventureSection from './CreateAdventureSection.vue'
import CreateCatalogPickers, { type LorebookPolicy } from './CreateCatalogPickers.vue'
import type { LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import type { AdventureIssueKey, AdventureSummary } from '@/features/create/adventureSelection'
import { useAppLocale } from '@/lib/i18n'

export type LaunchMode = 'template' | 'custom' | 'adventure' | 'seed'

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
  lorebookPolicy: LorebookPolicy
  activeWorldName: string
  activeWorldDesc: string
  aiSeed: string
  craftingWorld: boolean
  craftingRule: boolean
  adventureCatalogue: AdventureSummary[]
  adventureSelectedKey: string
  selectedAdventure?: AdventureSummary
  adventureIssue: AdventureIssueKey
  adventureLoading: boolean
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
const aiAssistOpen = ref(false)
</script>

<template>
  <div class="space-y-6">
    <div class="grid grid-cols-2 sm:grid-cols-4 gap-2">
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

    <div v-if="launchMode === 'seed'" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-5 space-y-3">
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
      <CreateCatalogPickers v-if="launchMode === 'template'" section="worlds" :worlds="worlds" :selected-world-id="selectedWorldId" @select-world="emit('select-world', $event)" />

      <div v-else-if="launchMode === 'custom'" class="rounded-xl border border-[var(--accent-border)]/70 bg-[var(--accent-soft)]/30 p-3.5 space-y-2.5">
        <button type="button" class="w-full flex items-center justify-between gap-2 text-xs font-semibold text-[var(--accent-strong)] cursor-pointer" @click="aiAssistOpen = !aiAssistOpen">
          <span class="inline-flex items-center gap-1.5"><Wand2 class="h-3.5 w-3.5" /><span>{{ t('aiAssistToggle') }}</span></span>
          <ChevronUp v-if="aiAssistOpen" class="h-4 w-4" /><ChevronDown v-else class="h-4 w-4" />
        </button>
        <template v-if="aiAssistOpen">
          <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('aiAssistHint') }}</p>
          <div class="flex flex-col sm:flex-row gap-2">
            <DfInput :model-value="aiSeed" :placeholder="t('openingPromptPlaceholder')" class="flex-1" @update:model-value="emit('update:aiSeed', String($event))" @keydown.enter.prevent="emit('ai-craft-world')" />
            <DfButton size="sm" variant="primary" :loading="craftingWorld" @click="emit('ai-craft-world')">{{ t('aiGenerateWorld') }}</DfButton>
            <DfButton size="sm" variant="outline" :loading="craftingRule" @click="emit('ai-craft-rule')">{{ t('createCustomRule') }}</DfButton>
          </div>
        </template>
      </div>

      <CreateAdventureSection
        v-else-if="launchMode === 'adventure'"
        :catalogue="adventureCatalogue"
        :selected-key="adventureSelectedKey"
        :selected-adventure="selectedAdventure"
        :rules="rules"
        :worlds="worlds"
        :issue="adventureIssue"
        :loading="adventureLoading"
        @select-adventure="emit('select-adventure', $event)"
        @apply-compatible-rule="emit('select-rule', $event)"
        @apply-recommended-world="emit('apply-recommended-world', $event)"
        @switch-free="emit('switch-mode', 'template')"
      />

      <div class="space-y-3">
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

      <CreateCatalogPickers section="rules" :rules="rules" :selected-rule-id="selectedRuleId" @select-rule="emit('select-rule', $event)" />

      <CreateCatalogPickers
        section="lorebooks"
        :worlds="worlds"
        :lorebooks="displayedLorebooks"
        :selected-lorebook-ids="selectedLorebookIds"
        :excluded-default-lorebook-ids="excludedDefaultLorebookIds"
        :selected-world-id="selectedWorldId"
        :has-world-default-lore="launchMode === 'template' && Boolean(selectedWorldId)"
        :lorebook-policy="lorebookPolicy"
        @update:lorebook-policy="emit('update:lorebookPolicy', $event)"
        @toggle-lorebook="emit('toggle-lorebook', $event)"
        @exclude-default-lorebook="emit('exclude-default-lorebook', $event)"
        @restore-default-lorebooks="emit('restore-default-lorebooks')"
      />
    </template>
  </div>
</template>

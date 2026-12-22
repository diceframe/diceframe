<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { BookOpen, Compass, Dices, Gamepad2, ScrollText, Shield, Sparkles, Swords } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'
import { useGuidedTour } from '@/components/guide/useGuidedTour'

defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: [] }>()

const { t } = useAppLocale()
const { hasCurrentGuide, startCurrent } = useGuidedTour()

function startPageTour() {
  emit('close')
  void nextTick(() => startCurrent())
}
const tab = ref<'concepts' | 'rules' | 'dice' | 'play'>('concepts')

const TABS = [
  { id: 'concepts' as const, icon: Compass, labelKey: 'playbookTabConcepts' },
  { id: 'rules' as const, icon: Swords, labelKey: 'playbookTabRules' },
  { id: 'dice' as const, icon: Dices, labelKey: 'playbookTabDice' },
  { id: 'play' as const, icon: Gamepad2, labelKey: 'playbookTabPlay' },
] as const
</script>

<template>
  <DfModal :open="open" :title="t('playbookTitle')" :subtitle="t('playbookSubtitle')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-4 text-xs">
      <div class="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
        <button
          v-for="item in TABS"
          :key="item.id"
          type="button"
          class="h-9 px-2.5 rounded-xl border inline-flex items-center justify-center gap-1.5 font-semibold transition-colors cursor-pointer"
          :class="tab === item.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="tab = item.id"
        >
          <component :is="item.icon" class="h-3.5 w-3.5 shrink-0" />
          <span class="truncate">{{ t(item.labelKey) }}</span>
        </button>
      </div>

      <!-- Tab 1: 4-Piece Mental Model -->
      <div v-if="tab === 'concepts'" class="space-y-3">
        <div class="rounded-xl border border-[var(--accent-border)]/70 bg-[var(--accent-soft)]/35 px-3.5 py-2.5 font-semibold text-[var(--text-primary)]">
          {{ t('conceptFormulaBanner') }}
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-1">
            <strong class="inline-flex items-center gap-1.5 text-[var(--text-primary)]"><Compass class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('conceptWorldTitle') }}</strong>
            <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('conceptWorldDesc') }}</p>
          </div>
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-1">
            <strong class="inline-flex items-center gap-1.5 text-[var(--text-primary)]"><Shield class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('conceptRuleTitle') }}</strong>
            <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('conceptRuleDesc') }}</p>
          </div>
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-1">
            <strong class="inline-flex items-center gap-1.5 text-[var(--text-primary)]"><BookOpen class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('conceptLorebookTitle') }}</strong>
            <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('conceptLorebookDesc') }}</p>
          </div>
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-1">
            <strong class="inline-flex items-center gap-1.5 text-[var(--text-primary)]"><ScrollText class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('conceptAdventureTitle') }}</strong>
            <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('conceptAdventureDesc') }}</p>
          </div>
        </div>
        <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('conceptMixExample') }}</p>
      </div>

      <!-- Tab 2: Picking a Rule -->
      <div v-else-if="tab === 'rules'" class="space-y-2.5">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-1">
          <strong class="text-emerald-400">{{ t('ruleTierStory') }} · {{ t('ruleStyleStory') }}</strong>
          <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('playbookRuleStoryDesc') }}</p>
        </div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-1">
          <strong class="text-[var(--accent-strong)]">{{ t('ruleStyleCombat') }}</strong>
          <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('playbookRuleCombatDesc') }}</p>
        </div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-1">
          <strong class="text-[var(--warning)]">{{ t('ruleStyleInvestigation') }}</strong>
          <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('playbookRuleInvestigationDesc') }}</p>
        </div>
      </div>

      <!-- Tab 3: Dice & Attributes -->
      <div v-else-if="tab === 'dice'" class="space-y-2.5">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-1.5">
          <strong class="text-[var(--text-primary)]">{{ t('playbookDiceWhyTitle') }}</strong>
          <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('playbookDiceWhyDesc') }}</p>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-1">
            <strong class="text-[var(--accent-strong)]">D20 ({{ t('playbookDiceHighWins') }})</strong>
            <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('ruleDiceHintD20') }}</p>
          </div>
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-1">
            <strong class="text-[var(--warning)]">D100 ({{ t('playbookDiceLowWins') }})</strong>
            <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('ruleDiceHintD100') }}</p>
          </div>
        </div>
        <p class="rounded-xl border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/30 px-3.5 py-2.5 text-[var(--text-primary)] leading-relaxed">
          <Sparkles class="h-3.5 w-3.5 inline mr-1 text-[var(--accent-strong)]" />
          {{ t('playbookDiceTip') }}
        </p>
      </div>

      <!-- Tab 4: Playing Your First Turn -->
      <div v-else class="space-y-2.5">
        <ol class="space-y-2 pl-4 list-decimal text-[var(--text-secondary)] leading-relaxed">
          <li>{{ t('playbookPlayStep1') }}</li>
          <li>{{ t('playbookPlayStep2') }}</li>
          <li>{{ t('playbookPlayStep3') }}</li>
          <li>{{ t('playbookPlayStep4') }}</li>
        </ol>
      </div>
    </div>

    <template #footer>
      <DfButton v-if="hasCurrentGuide" size="sm" variant="outline" @click="startPageTour">{{ t('guidePlayPageTour') }}</DfButton>
      <DfButton size="sm" variant="primary" @click="emit('close')">{{ t('playbookGotIt') }}</DfButton>
    </template>
  </DfModal>
</template>

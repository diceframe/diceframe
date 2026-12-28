<script setup lang="ts">
import { Check, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  step: 1 | 2 | 3
  launchMode: 'template' | 'custom' | 'adventure' | 'seed'
  seedCode: string
  activeWorldName: string
  activeRuleDisplayName: string
  loreSummaryLabel: string
  soloMode: boolean
  partyCount: number
  creating: boolean
  canLaunch: boolean
}>()

const emit = defineEmits<{
  'select-step': [step: 1 | 2 | 3]
  launch: []
}>()

const { t } = useAppLocale()
</script>

<template>
  <aside class="lg:sticky lg:top-6 space-y-4">
    <nav class="df-glass-panel rounded-2xl p-1.5 lg:p-2.5 grid grid-cols-3 gap-1 lg:block lg:space-y-1">
      <button
        v-for="item in ([
          { n: 1 as const, label: t('createStepWorld') },
          { n: 2 as const, label: t('createStepParty') },
          { n: 3 as const, label: t('createStepPrefs') },
        ])"
        :key="item.n"
        type="button"
        class="w-full min-w-0 flex items-center justify-center lg:justify-start gap-1.5 lg:gap-2.5 px-2 py-2 lg:px-3 lg:py-2.5 rounded-xl text-xs font-medium text-left transition-colors cursor-pointer"
        :class="step === item.n ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] border border-[var(--accent-border)] font-semibold' : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]'"
        @click="emit('select-step', item.n)"
      >
        <span class="h-6 w-6 rounded-full grid place-items-center text-[11px] font-mono shrink-0" :class="step === item.n ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-bold' : step > item.n ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'">
          <Check v-if="step > item.n" class="h-3.5 w-3.5" /><span v-else>{{ item.n }}</span>
        </span>
        <span class="truncate">{{ item.label }}</span>
      </button>
    </nav>

    <div class="hidden lg:block rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2 text-xs">
      <strong class="block text-[11px] uppercase tracking-wider text-[var(--accent-strong)]">{{ t('currentCampaign') }}</strong>
      <div class="space-y-1 text-[var(--text-secondary)]">
        <p class="font-semibold text-[var(--text-primary)] truncate">{{ launchMode === 'seed' ? (seedCode.trim() || t('launchModeSeed')) : (activeWorldName.trim() || t('unnamedAdventure')) }}</p>
        <template v-if="launchMode !== 'seed'">
          <p class="truncate">{{ activeRuleDisplayName || '—' }}</p>
          <p class="truncate">{{ t('lorebook') }} · {{ loreSummaryLabel }}</p>
        </template>
        <p>{{ soloMode ? t('soloMode') : t('multiplayerMode') }} · {{ partyCount }} {{ t('player') }}</p>
      </div>
      <DfButton size="sm" variant="primary" class="w-full mt-2" :loading="creating" :disabled="!canLaunch" @click="emit('launch')">
        <Sparkles class="h-3.5 w-3.5" /><span>{{ t('startAdventure') }}</span>
      </DfButton>
    </div>
  </aside>
</template>

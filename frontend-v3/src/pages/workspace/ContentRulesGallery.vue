<script setup lang="ts">
import { Edit3, Shield, Sparkles, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { RuleSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleDescription, resolveRuleTitle } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'
import type { ContentRulesSubTab } from './useContentPages'

const props = defineProps<{
  filteredRules: RuleSummary[]
  gameplays: Array<Record<string, unknown>>
  rulesSubTab: ContentRulesSubTab
}>()

const emit = defineEmits<{
  edit: [rule: RuleSummary]
  'ai-refine': [rule: RuleSummary]
  remove: [rule: RuleSummary]
  'start-gameplay': [gp: Record<string, unknown>]
}>()

const { locale, t } = useAppLocale()
const { resolveCoverUrl } = useThemeState()
</script>

<template>
  <!-- RULES & GAMEPLAY MODES DIRECTORY -->
  <div v-if="props.rulesSubTab === 'rules'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
    <article v-for="r in props.filteredRules" :key="r.rule_id" class="bg-[var(--bg-surface-1)] group relative rounded-2xl overflow-hidden border border-[var(--border-subtle)] hover:border-[var(--accent-border)] min-h-[188px] p-5 flex flex-col justify-between gap-3">
      <div class="pointer-events-none absolute inset-0 bg-cover bg-center opacity-50 transition-transform duration-500 group-hover:scale-105" :style="{ backgroundImage: `url('${resolveCoverUrl(null, r.rule_id)}')` }" />
      <div class="pointer-events-none absolute inset-0 bg-gradient-to-b from-[var(--bg-surface-1)]/70 to-[var(--bg-surface-1)]/95" />
      <div class="relative z-10 flex items-start justify-between gap-2">
        <div class="flex items-center gap-2 min-w-0">
          <Shield class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
          <strong class="df-display text-base font-bold text-[var(--text-primary)] truncate">{{ resolveRuleTitle(r, locale) }}</strong>
        </div>
        <div class="flex gap-1 shrink-0">
          <button v-if="r.custom" type="button" class="h-7 w-7 rounded-lg bg-[var(--bg-surface-2)] hover:bg-[var(--accent-soft)] grid place-items-center text-[var(--accent-strong)] cursor-pointer" :title="t('ruleAiRefineBtn')" :aria-label="t('ruleAiRefineBtn')" data-testid="rule-card-ai-refine" @click="emit('ai-refine', r)"><Sparkles class="h-3.5 w-3.5" /></button>
          <button type="button" class="h-7 w-7 rounded-lg bg-[var(--bg-surface-2)] hover:bg-[var(--bg-hover)] grid place-items-center text-[var(--text-primary)] cursor-pointer" :aria-label="t('edit')" @click="emit('edit', r)"><Edit3 class="h-3.5 w-3.5" /></button>
          <button v-if="r.custom" type="button" class="h-7 w-7 rounded-lg bg-[var(--bg-surface-2)] hover:bg-[var(--danger-soft)] grid place-items-center text-[var(--danger)] cursor-pointer" :aria-label="t('delete')" @click="emit('remove', r)"><Trash2 class="h-3.5 w-3.5" /></button>
        </div>
      </div>
      <p class="relative z-10 text-xs text-[var(--text-secondary)] leading-relaxed line-clamp-3">{{ resolveRuleDescription(r, locale) || t('noDescription') }}</p>
      <div class="relative z-10 flex flex-wrap items-center gap-1.5 pt-1 text-[10.5px]">
        <span v-if="r.gm_title" class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--border-subtle)]">{{ r.gm_title }}</span>
        <span v-if="r.dice || r.mechanics" class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)] border border-[var(--border-subtle)] font-mono">{{ r.dice || r.mechanics }}</span>
        <span v-if="r.combat_model" class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)] border border-[var(--border-subtle)]">{{ r.combat_model }}</span>
        <span v-if="r.ruleset_runtime?.id" class="px-2 py-0.5 rounded-full bg-[var(--success-soft)] text-[var(--success)] border border-[var(--success)]/25 font-mono">{{ r.ruleset_runtime.id }}</span>
      </div>
    </article>
  </div>
  <div v-else class="grid grid-cols-1 md:grid-cols-3 gap-4">
    <p v-if="!props.gameplays.length" class="col-span-full df-glass-panel rounded-2xl py-14 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
    <article v-for="(gp, i) in props.gameplays" :key="String(gp.mode_id || gp.id || i)" class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-3">
      <div class="space-y-2">
        <div class="flex items-center justify-between gap-2">
          <strong class="df-display text-base font-bold text-[var(--text-primary)]">
            {{ gp.name || gp.title || (gp.mode_id === 'free' ? t('gameplayModeFreeTitle') : gp.mode_id === 'adventure' ? t('gameplayModeAdventureTitle') : gp.mode_id === 'gal' ? t('gameplayModeGalTitle') : String(gp.mode_id || gp.id || '')) }}
          </strong>
          <span class="px-2 py-0.5 rounded-full text-[10.5px] font-medium" :class="gp.status === 'unavailable' ? 'bg-[var(--warning-soft)] text-[var(--warning)]' : 'bg-[var(--success-soft)] text-[var(--success)]'">
            {{ gp.source === 'builtin' ? t('gameplaySourceBuiltin') : String(gp.source || t('ready')) }}
          </span>
        </div>
        <p class="text-xs text-[var(--text-secondary)] leading-relaxed">
          {{ gp.description || (gp.mode_id === 'free' ? t('gameplayModeFreeDesc') : gp.mode_id === 'adventure' ? t('gameplayModeAdventureDesc') : gp.mode_id === 'gal' ? t('gameplayModeGalDesc') : t('noDescription')) }}
        </p>
        <div class="flex flex-wrap gap-1.5 text-[10.5px] font-mono text-[var(--text-muted)]">
          <span v-if="gp.mode_id" class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)]">{{ gp.mode_id }}</span>
          <span v-if="gp.progression_mode" class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)]">{{ gp.progression_mode }}</span>
        </div>
      </div>
      <div class="pt-2 border-t border-[var(--border-subtle)] flex justify-end">
        <DfButton size="xs" variant="accent-soft" @click="emit('start-gameplay', gp)">
          <span>{{ t('startAdventure') }}</span>
        </DfButton>
      </div>
    </article>
  </div>
</template>

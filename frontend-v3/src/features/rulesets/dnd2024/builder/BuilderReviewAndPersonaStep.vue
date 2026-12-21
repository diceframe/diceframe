<script setup lang="ts">
import { computed } from 'vue'
import { AlertTriangle, CheckCircle2, Sparkles } from 'lucide-vue-next'
import { formatWorkbenchIssue, type Issue, type PersonaSlotKey, type Requirement } from '@/features/rulesets/workbench'
import { useAppLocale } from '@/lib/i18n'
import { stepForIssueField, type BuilderStep } from './builderTypes'

const props = defineProps<{
  personaRequirement: Requirement | null
  persona: Record<string, string>
  issues: Issue[]
  isReady: boolean
}>()

const emit = defineEmits<{
  'set-persona': [slot: PersonaSlotKey, value: string]
  'jump-step': [step: BuilderStep]
}>()

const { t } = useAppLocale()

const slots = computed(() => props.personaRequirement?.persona?.slots || [
  { key: 'pronouns' as PersonaSlotKey, label: t('dossierPronouns'), limit: 40 },
  { key: 'appearance' as PersonaSlotKey, label: t('dossierAppearance'), limit: 300 },
  { key: 'personality' as PersonaSlotKey, label: t('dossierPersonality'), limit: 300 },
  { key: 'backstory' as PersonaSlotKey, label: t('background'), limit: 1200 },
  { key: 'ideals' as PersonaSlotKey, label: t('dossierIdeals'), limit: 240 },
  { key: 'bonds' as PersonaSlotKey, label: t('dossierBonds'), limit: 240 },
  { key: 'flaws' as PersonaSlotKey, label: t('dossierFlaws'), limit: 240 },
])

const suggestions = computed(() => props.personaRequirement?.persona?.suggestions || [])

function suggestionsFor(key: PersonaSlotKey) {
  return suggestions.value.filter(s => s.slot === key)
}

function stepLabelFor(iss: Issue): string {
  const step = stepForIssueField(iss.field, iss.requirement_id)
  if (step === 1) return t('builderStepIdentity')
  if (step === 2) return t('builderStepAbilities')
  if (step === 3) return t('builderStepProficiencies')
  return t('builderStepReview')
}
</script>

<template>
  <div class="space-y-4">
    <!-- Readiness & Clickable Validation Issues -->
    <section
      class="rounded-xl border p-3.5 space-y-2"
      :class="isReady ? 'border-[var(--success)]/50 bg-[var(--success-soft)]/30' : 'border-[var(--warning)]/50 bg-[var(--warning-soft)]/30'"
      data-testid="builder-validation-summary"
    >
      <div class="flex items-center gap-2 text-xs font-semibold" :class="isReady ? 'text-[var(--success)]' : 'text-[var(--warning)]'">
        <CheckCircle2 v-if="isReady" class="h-4 w-4 shrink-0" />
        <AlertTriangle v-else class="h-4 w-4 shrink-0" />
        <span>{{ isReady ? t('builderReadySummary') : t('builderIssuesSummary', { count: issues.length }) }}</span>
      </div>
      <div v-if="issues.length" class="space-y-1">
        <button
          v-for="(iss, idx) in issues"
          :key="`${iss.code}-${iss.field || ''}-${iss.message || idx}`"
          type="button"
          class="w-full text-left rounded-lg px-2.5 py-1.5 text-xs bg-[var(--bg-surface-1)]/75 hover:bg-[var(--bg-surface-1)] text-[var(--text-primary)] flex items-center justify-between gap-2 cursor-pointer"
          @click="emit('jump-step', stepForIssueField(iss.field, iss.requirement_id))"
        >
          <span class="min-w-0 flex items-center gap-2">
            <span class="px-1.5 py-0.5 rounded bg-[var(--warning-soft)] text-[var(--warning)] text-[10px] font-semibold shrink-0">
              {{ stepLabelFor(iss) }}
            </span>
            <span class="truncate">{{ formatWorkbenchIssue(t, iss) }}</span>
          </span>
          <span class="text-[11px] text-[var(--accent-strong)] shrink-0">{{ t('builderJumpToFix') }} →</span>
        </button>
      </div>
    </section>

    <!-- Persona & Roleplay Fields -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-3">
      <h4 class="text-xs font-semibold text-[var(--text-primary)]">{{ t('dossierTabProfile') }}</h4>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <label
          v-for="slot in slots"
          :key="slot.key"
          class="space-y-1"
          :class="slot.key === 'backstory' ? 'sm:col-span-2' : ''"
        >
          <div class="flex items-center justify-between text-[11px]">
            <span class="font-medium text-[var(--text-secondary)]">{{ slot.label }}</span>
            <span class="font-mono text-[var(--text-muted)]">{{ (persona[slot.key] || '').length }} / {{ slot.limit }}</span>
          </div>
          <textarea
            :rows="slot.key === 'backstory' ? 3 : 2"
            :maxlength="slot.limit"
            :value="persona[slot.key] || ''"
            class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-2 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)] resize-y"
            @input="emit('set-persona', slot.key, ($event.target as HTMLTextAreaElement).value)"
          />
          <div v-if="suggestionsFor(slot.key).length" class="flex flex-wrap gap-1 pt-0.5">
            <button
              v-for="(sug, i) in suggestionsFor(slot.key).slice(0, 3)"
              :key="i"
              type="button"
              class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--accent-border)] text-[10.5px] text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer max-w-full truncate"
              @click="emit('set-persona', slot.key, sug.text)"
            >
              <Sparkles class="h-2.5 w-2.5 shrink-0 text-[var(--accent-strong)]" />
              <span class="truncate">{{ sug.text }}</span>
            </button>
          </div>
        </label>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { Sparkles, Wand2 } from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'
import { clampPercent } from '../characterDossier'
import type { FullDossierSpellcasting } from '../fullDossierModel'

defineProps<{
  spellcasting: FullDossierSpellcasting
}>()

const { t } = useAppLocale()
</script>

<template>
  <div class="space-y-4" data-testid="full-dossier-spells">
    <!-- Core Spellcasting Metrics -->
    <div v-if="spellcasting.abilityLabel" class="grid grid-cols-3 gap-2.5">
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('dossierSpellAbility') }}</div>
        <div class="mt-1 text-base font-bold text-[var(--text-primary)]">{{ spellcasting.abilityLabel }}</div>
      </div>
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('rulesetTermSpellAttack') }}</div>
        <div class="mt-1 font-mono text-base font-bold text-[var(--accent-strong)]">{{ spellcasting.attackBonus }}</div>
      </div>
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('dossierSpellSaveDc') }}</div>
        <div class="mt-1 font-mono text-base font-bold text-[var(--text-primary)]">{{ spellcasting.saveDc }}</div>
      </div>
    </div>

    <!-- Spell Slots -->
    <section v-if="spellcasting.slots.length" class="space-y-2">
      <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] inline-flex items-center gap-1.5">
        <Wand2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('dossierSpellSlots') }}
      </h4>
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-5 gap-2">
        <div
          v-for="slot in spellcasting.slots"
          :key="slot.level"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5 space-y-1.5"
        >
          <div class="text-[11px] text-[var(--text-muted)]">{{ t('dossierSpellSlotLevel', { level: slot.level }) }}</div>
          <div class="font-mono text-base font-bold text-[var(--text-primary)]">
            {{ slot.current }} <span class="text-xs font-normal text-[var(--text-muted)]">/ {{ slot.max }}</span>
          </div>
          <div class="h-1.5 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
            <div class="h-full rounded-full bg-[var(--accent)]" :style="{ width: `${clampPercent(slot.current, slot.max)}%` }" />
          </div>
        </div>
      </div>
    </section>

    <!-- Cantrips -->
    <section v-if="spellcasting.cantrips.length" class="space-y-2">
      <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] inline-flex items-center gap-1.5">
        <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('dossierCantrips') }}
      </h4>
      <div class="flex flex-wrap gap-1.5">
        <span
          v-for="sp in spellcasting.cantrips"
          :key="sp"
          class="px-2.5 py-1 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 text-xs text-[var(--text-primary)]"
        >
          {{ sp }}
        </span>
      </div>
    </section>

    <!-- Prepared / Known Spells -->
    <section v-if="spellcasting.preparedSpells.length" class="space-y-2">
      <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('dossierPreparedSpells') }}</h4>
      <div class="flex flex-wrap gap-1.5">
        <span
          v-for="sp in spellcasting.preparedSpells"
          :key="sp"
          class="px-2.5 py-1 rounded-full border border-[var(--accent-border)]/55 bg-[var(--accent-soft)]/20 text-xs text-[var(--text-primary)]"
        >
          {{ sp }}
        </span>
      </div>
    </section>

    <!-- Origin Feat Spells -->
    <section v-for="row in spellcasting.featSpells" :key="row.feat" class="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3">
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
        <strong class="text-[var(--text-primary)]">{{ row.feat }}</strong>
        <span v-if="row.ability" class="text-[11px] text-[var(--text-muted)]">{{ t('dossierSpellAbility') }}: {{ row.ability }}</span>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <span
          v-for="sp in row.cantrips"
          :key="sp"
          class="px-2.5 py-0.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-xs text-[var(--text-secondary)]"
        >
          {{ sp }}
        </span>
        <span
          v-if="row.spell"
          class="px-2.5 py-0.5 rounded-full border text-xs"
          :class="row.freeCastUsed ? 'border-[var(--border-subtle)] text-[var(--text-muted)] line-through' : 'border-[var(--accent-border)] bg-[var(--accent-soft)]/25 text-[var(--accent-strong)]'"
        >
          {{ row.spell }} · {{ row.freeCastUsed ? t('dossierFreeCastUsed') : t('dossierFreeCastReady') }}
        </span>
      </div>
    </section>
  </div>
</template>

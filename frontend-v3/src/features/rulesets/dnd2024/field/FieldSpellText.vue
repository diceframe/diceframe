<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'
import { SCHOOL_KEYS } from './adjudicationSupport'

const props = defineProps<{
  spell: RulesetCombatSpell | null
}>()

const { t } = useAppLocale()

const schoolLabel = computed(() => {
  const school = String(props.spell?.school || '').toLowerCase()
  const key = SCHOOL_KEYS[school]
  return key ? t(key) : school
})

const componentsText = computed(() => {
  const list = props.spell?.components || []
  return list.map(item => String(item)).join(', ')
})

const hasMeta = computed(() => {
  const spell = props.spell
  return Boolean(spell && (spell.casting_time || spell.range_text || spell.duration))
})

const needsGmReply = computed(() => Boolean(
  props.spell?.adjudication && props.spell.needs_gm_reply !== false,
))
</script>

<template>
  <div
    v-if="spell"
    class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/60 p-3 space-y-2"
    data-testid="field-spell-text"
  >
    <div class="flex flex-wrap items-center gap-1.5">
      <span class="text-xs font-semibold text-[var(--text-primary)]">{{ spell.name }}</span>
      <span class="text-[11px] text-[var(--text-muted)]">
        {{ t('fieldSpellLevelTag', { level: spell.level ?? 0 }) }}
      </span>
      <span v-if="schoolLabel" class="rounded bg-[var(--bg-surface-2)] px-1.5 py-0.5 text-[11px] text-[var(--text-secondary)]">
        {{ schoolLabel }}
      </span>
      <span v-if="spell.concentration" class="rounded bg-[var(--accent-soft)] px-1.5 py-0.5 text-[11px] text-[var(--accent-strong)]">
        {{ t('fieldSpellConcentration') }}
      </span>
      <span v-if="spell.ritual" class="rounded bg-[var(--bg-surface-2)] px-1.5 py-0.5 text-[11px] text-[var(--text-secondary)]">
        {{ t('fieldSpellRitual') }}
      </span>
      <span
        v-if="spell.adjudication && needsGmReply"
        class="rounded bg-[var(--accent-soft)] px-1.5 py-0.5 text-[11px] text-[var(--accent-strong)]"
      >
        {{ t('fieldSpellAdjudicationBadge') }}
      </span>
      <span
        v-else-if="spell.adjudication"
        class="rounded bg-[var(--bg-surface-2)] px-1.5 py-0.5 text-[11px] text-[var(--text-secondary)]"
      >
        {{ t('fieldSpellAdjudicationAutoBadge') }}
      </span>
    </div>

    <dl v-if="hasMeta" class="grid grid-cols-1 sm:grid-cols-3 gap-1 text-[11px] text-[var(--text-secondary)]">
      <div v-if="spell.casting_time">
        <dt class="text-[var(--text-muted)]">{{ t('fieldSpellCastingTime') }}</dt>
        <dd>{{ spell.casting_time }}</dd>
      </div>
      <div v-if="spell.range_text">
        <dt class="text-[var(--text-muted)]">{{ t('fieldSpellRange') }}</dt>
        <dd>{{ spell.range_text }}</dd>
      </div>
      <div v-if="spell.duration">
        <dt class="text-[var(--text-muted)]">{{ t('fieldSpellDuration') }}</dt>
        <dd>{{ spell.duration }}</dd>
      </div>
    </dl>

    <p v-if="componentsText" class="text-[11px] text-[var(--text-secondary)]">
      <span class="text-[var(--text-muted)]">{{ t('fieldSpellComponents') }}:</span>{{ componentsText }}
    </p>
    <p v-if="spell.material_text" class="text-[11px] text-[var(--text-secondary)]">
      <span class="text-[var(--text-muted)]">{{ t('fieldSpellMaterial') }}:</span>{{ spell.material_text }}
    </p>

    <p v-if="spell.description" class="whitespace-pre-line text-xs leading-relaxed text-[var(--text-secondary)]">
      {{ spell.description }}
    </p>
    <p v-if="spell.adjudication" class="text-[11px] text-[var(--text-muted)]">
      {{ needsGmReply ? t('fieldSpellAdjudicationNote') : t('fieldSpellAdjudicationAutoNote') }}
    </p>
  </div>
</template>

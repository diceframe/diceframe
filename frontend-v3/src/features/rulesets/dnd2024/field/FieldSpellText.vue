<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'

const props = defineProps<{ spell: RulesetCombatSpell }>()
const { t } = useAppLocale()

const componentsLine = computed(() => {
  const components = (props.spell.components || []).map(item => String(item || '').trim()).filter(Boolean).join(', ')
  const material = String(props.spell.material_text || '').trim()
  if (!components && !material) return ''
  return [components, material].filter(Boolean).join(' — ')
})

const metaLine = computed(() => {
  const parts = [
    props.spell.casting_time,
    props.spell.range_text,
    props.spell.duration,
    props.spell.concentration ? t('fieldNarrativeConcentration') : '',
    props.spell.ritual ? t('fieldRitualCast') : '',
  ]
  return parts.map(part => String(part || '').trim()).filter(Boolean).join(' · ')
})
</script>

<template>
  <div
    v-if="spell.description || spell.narrative"
    data-testid="field-spell-text"
    class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 space-y-1"
  >
    <p class="text-xs font-medium text-[var(--text-primary)]">
      {{ spell.name }} (Lv.{{ spell.level ?? 0 }})<span v-if="spell.school"> · {{ spell.school }}</span>
    </p>
    <p v-if="metaLine" class="text-[11px] text-[var(--text-muted)]">{{ metaLine }}</p>
    <p v-if="componentsLine" class="text-[11px] text-[var(--text-muted)]">
      {{ t('fieldNarrativeComponents') }}: {{ componentsLine }}
    </p>
    <p v-if="spell.description" class="text-xs text-[var(--text-secondary)] whitespace-pre-line">{{ spell.description }}</p>
    <p v-if="spell.narrative" class="text-[11px] text-[var(--text-muted)]">{{ t('fieldNarrativeFlowHint') }}</p>
  </div>
</template>

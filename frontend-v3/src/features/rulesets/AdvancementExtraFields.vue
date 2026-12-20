<script setup lang="ts">
import { useAppLocale } from '@/lib/i18n'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { computeSpellLimit, unavailableReasonKey, type FeaturePick } from './advancementHelpers'

type SpellListKey = 'cantrip_refs' | 'prepared_spell_refs' | 'spellbook_refs'

const props = defineProps<{
  knownFormsReq: JsonRecord | null
  knownForms: string[]
  metamagicReq: JsonRecord | null
  metamagicPicks: string[]
  metamagicReplaceReq: JsonRecord | null
  metamagicDrop: string
  metamagicAdd: string
  featureChoiceReqs: JsonRecord[]
  featureSelections: Record<string, FeaturePick[]>
  featureBindChoice: Record<string, string>
  spellReq: JsonRecord | null
  spellbookBaseline: number
  selectedSpells: (key: SpellListKey) => string[]
}>()

const emit = defineEmits<{
  toggleKnownForm: [refId: string]
  toggleMetamagic: [val: string]
  'update:metamagicDrop': [val: string]
  'update:metamagicAdd': [val: string]
  syncMetamagicReplace: []
  toggleFeatureOption: [spec: JsonRecord, option: JsonRecord]
  setFeatureBind: [optionValue: string, bindValue: string]
  toggleSpell: [key: SpellListKey, refId: string]
}>()

const { t } = useAppLocale()

function featureBindValue(option: JsonRecord): string {
  const key = String(option.value)
  if (props.featureBindChoice[key]) return props.featureBindChoice[key]!
  const opts = (option.bind_options as JsonRecord[] | undefined) || []
  return String(opts.find(row => row.available !== false)?.value || '')
}
</script>

<template>
  <!-- Wild Shape Known Forms -->
  <fieldset v-if="knownFormsReq" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2 text-xs">
    <legend class="px-1.5 font-semibold text-[var(--text-primary)]">
      {{ t('advWildShapeTitle', { picked: knownForms.length, limit: Number(knownFormsReq.count || 0) }) }}
    </legend>
    <div class="flex flex-wrap gap-1.5">
      <button
        v-for="opt in (knownFormsReq.options as JsonRecord[])"
        :key="String(opt.value)"
        type="button"
        class="px-2.5 py-1 rounded-full border text-xs cursor-pointer"
        :class="knownForms.includes(String(opt.value))
          ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
        @click="emit('toggleKnownForm', String(opt.value))"
      >
        {{ opt.name || opt.value }} (CR {{ opt.cr }})
      </button>
    </div>
  </fieldset>

  <!-- Metamagic & Optional Replacement -->
  <fieldset v-if="metamagicReq" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2 text-xs">
    <legend class="px-1.5 font-semibold text-[var(--text-primary)]">
      {{ t('advMetamagicTitle', { picked: metamagicPicks.length, limit: Number(metamagicReq.count || 0) }) }}
    </legend>
    <div class="flex flex-wrap gap-1.5">
      <button
        v-for="opt in (metamagicReq.options as JsonRecord[])"
        :key="String(opt.value)"
        type="button"
        class="px-2.5 py-1 rounded-full border text-xs cursor-pointer"
        :class="metamagicPicks.includes(String(opt.value))
          ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
        @click="emit('toggleMetamagic', String(opt.value))"
      >
        {{ opt.name || opt.value }}
      </button>
    </div>
  </fieldset>

  <fieldset v-if="metamagicReplaceReq" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2 text-xs">
    <legend class="px-1.5 font-semibold text-[var(--text-primary)]">{{ t('advMetamagicReplace') }}</legend>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <select
        :value="metamagicDrop"
        class="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs"
        @change="emit('update:metamagicDrop', ($event.target as HTMLSelectElement).value); emit('syncMetamagicReplace')"
      >
        <option value="">{{ t('advKeepAll') }}</option>
        <option v-for="val in ((metamagicReplaceReq.known as string[]) || [])" :key="val" :value="val">{{ val }}</option>
      </select>
      <select
        :value="metamagicAdd"
        class="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs"
        @change="emit('update:metamagicAdd', ($event.target as HTMLSelectElement).value); emit('syncMetamagicReplace')"
      >
        <option value="">{{ t('advChoosePlaceholder') }}</option>
        <option v-for="opt in ((metamagicReplaceReq.options as JsonRecord[]) || [])" :key="String(opt.value)" :value="String(opt.value)">
          {{ opt.name || opt.value }}
        </option>
      </select>
    </div>
  </fieldset>

  <!-- Feature Choices (Invocations, Fighting Styles, Expertise, etc.) -->
  <fieldset
    v-for="spec in featureChoiceReqs"
    :key="String(spec.id)"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2 text-xs"
  >
    <legend class="px-1.5 font-semibold text-[var(--text-primary)]">
      {{ String(spec.feature_id || spec.id).replaceAll('_', ' ') }} ({{ (featureSelections[String(spec.id)] || []).length }}/{{ Number(spec.count || 1) }})
    </legend>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
      <div
        v-for="opt in ((spec.options as JsonRecord[]) || [])"
        :key="String(opt.value)"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2 space-y-1"
        :class="{ 'opacity-50': opt.available === false }"
      >
        <label class="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            :disabled="opt.available === false"
            :checked="(featureSelections[String(spec.id)] || []).some(p => p.ref === String(opt.value) && (p.object_ref || '') === ((opt.bind_options as JsonRecord[] | undefined)?.length ? featureBindValue(opt) : ''))"
            @change="emit('toggleFeatureOption', spec, opt)"
          >
          <span class="font-medium text-[var(--text-primary)]">{{ opt.name || opt.value }}</span>
        </label>
        <small v-if="opt.available === false" class="block text-[10.5px] text-[var(--danger)]">
          {{ t(unavailableReasonKey(opt.unavailable_reasons)) }}
        </small>
        <select
          v-if="Array.isArray(opt.bind_options) && opt.bind_options.length"
          :value="featureBindValue(opt)"
          class="w-full h-7 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-1.5 text-[11px]"
          @change="emit('setFeatureBind', String(opt.value), ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="b in (opt.bind_options as JsonRecord[])" :key="String(b.value)" :value="String(b.value)" :disabled="b.available === false">
            {{ b.value }}
          </option>
        </select>
      </div>
    </div>
  </fieldset>

  <!-- Class Spells (Cantrips / Spellbook / Prepared) -->
  <fieldset v-if="spellReq" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-3 text-xs">
    <legend class="px-1.5 font-semibold text-[var(--text-primary)]">{{ t('advSpellChoicesTitle') }}</legend>
    <div v-if="Array.isArray(spellReq.cantrips) && spellReq.cantrips.length" class="space-y-1.5">
      <div class="font-medium text-[var(--text-secondary)]">
        {{ t('advCantripsLabel', { chosen: selectedSpells('cantrip_refs').length, limit: computeSpellLimit(spellReq, 'cantrip_refs', spellbookBaseline) }) }}
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="sp in (spellReq.cantrips as JsonRecord[])"
          :key="String(sp.ref)"
          type="button"
          class="px-2.5 py-1 rounded-full border text-xs cursor-pointer"
          :class="selectedSpells('cantrip_refs').includes(String(sp.ref))
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
          @click="emit('toggleSpell', 'cantrip_refs', String(sp.ref))"
        >
          {{ sp.name }}
        </button>
      </div>
    </div>
    <div v-if="Number(spellReq.spellbook_minimum || 0) > 0 && Array.isArray(spellReq.leveled_spells)" class="space-y-1.5">
      <div class="font-medium text-[var(--text-secondary)]">
        {{ t('advSpellbookLabel', { chosen: selectedSpells('spellbook_refs').length, limit: computeSpellLimit(spellReq, 'spellbook_refs', spellbookBaseline) }) }}
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="sp in (spellReq.leveled_spells as JsonRecord[])"
          :key="`book-${sp.ref}`"
          type="button"
          class="px-2.5 py-1 rounded-full border text-xs cursor-pointer"
          :class="selectedSpells('spellbook_refs').includes(String(sp.ref))
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
          @click="emit('toggleSpell', 'spellbook_refs', String(sp.ref))"
        >
          {{ sp.name }} (Lv.{{ sp.level }})
        </button>
      </div>
    </div>
    <div v-if="Array.isArray(spellReq.leveled_spells) && spellReq.leveled_spells.length" class="space-y-1.5">
      <div class="font-medium text-[var(--text-secondary)]">
        {{ t('advPreparedLabel', { chosen: selectedSpells('prepared_spell_refs').length, limit: computeSpellLimit(spellReq, 'prepared_spell_refs', spellbookBaseline) }) }}
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="sp in (spellReq.leveled_spells as JsonRecord[])"
          :key="`prep-${sp.ref}`"
          type="button"
          :disabled="Number(spellReq.spellbook_minimum || 0) > 0 && !selectedSpells('spellbook_refs').includes(String(sp.ref))"
          class="px-2.5 py-1 rounded-full border text-xs cursor-pointer disabled:opacity-40"
          :class="selectedSpells('prepared_spell_refs').includes(String(sp.ref))
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
          @click="emit('toggleSpell', 'prepared_spell_refs', String(sp.ref))"
        >
          {{ sp.name }} (Lv.{{ sp.level }})
        </button>
      </div>
    </div>
  </fieldset>
</template>

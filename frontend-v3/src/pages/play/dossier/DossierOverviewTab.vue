<script setup lang="ts">
import { computed, ref } from 'vue'
import { Coins, Footprints, Heart, Shield, Sparkles, Star, Zap } from 'lucide-vue-next'
import ListExpandToggle from '@/components/common/ListExpandToggle.vue'
import { useAttrLabelPref } from '@/composables/useAttrLabelPref'
import { useAppLocale } from '@/lib/i18n'
import { clampPercent, hpToneClass } from '../characterDossier'
import type { FullDossierModel } from '../fullDossierModel'

const props = defineProps<{
  model: FullDossierModel
}>()

const { t } = useAppLocale()
const { preferEnglishAttr, togglePreferEnglishAttr } = useAttrLabelPref()

const hasDistinctAttrLang = computed(() =>
  props.model.abilities.some(a => a.localizedLabel !== a.englishLabel),
)
const hpPct = computed(() => clampPercent(props.model.hp, props.model.maxHp))
const hpTone = computed(() => hpToneClass(props.model.hp, props.model.maxHp))
const SKILL_PREVIEW_LIMIT = 12
const GENERIC_SKILL_PREVIEW_LIMIT = 6
const skillsExpanded = ref(false)
const genericSkillsExpanded = ref(false)
const visibleRulesetSkills = computed(() => (
  skillsExpanded.value ? props.model.rulesetSkills : props.model.rulesetSkills.slice(0, SKILL_PREVIEW_LIMIT)
))
const visibleGenericSkills = computed(() => (
  genericSkillsExpanded.value ? props.model.genericSkills : props.model.genericSkills.slice(0, GENERIC_SKILL_PREVIEW_LIMIT)
))

const FACT_ICONS = {
  shield: Shield,
  zap: Zap,
  move: Footprints,
  coins: Coins,
} as const
</script>

<template>
  <div class="space-y-4">
    <!-- Top Vitals & Key Facts -->
    <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
      <div v-if="model.maxHp > 0" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3">
        <div class="flex items-center justify-between text-[11px] text-[var(--text-muted)]">
          <span class="inline-flex items-center gap-1">
            <Heart class="h-3 w-3 text-[var(--danger)] fill-[var(--danger)]" />{{ t('hpLabel') }}
          </span>
          <span v-if="model.tempHp > 0" class="font-mono text-[var(--info)]">+{{ model.tempHp }} {{ t('dossierTempHp') }}</span>
        </div>
        <div class="mt-1 flex items-baseline gap-1">
          <strong class="df-display text-xl text-[var(--text-primary)]">{{ model.hp }}</strong>
          <span class="font-mono text-xs text-[var(--text-muted)]">/ {{ model.maxHp }}</span>
        </div>
        <div class="mt-2 h-1.5 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
          <div
            class="h-full rounded-full transition-all"
            :class="hpTone === 'tone-low' ? 'bg-[var(--danger)]' : hpTone === 'tone-mid' ? 'bg-[var(--warning)]' : 'bg-[var(--success)]'"
            :style="{ width: `${hpPct}%` }"
          />
        </div>
      </div>

      <div
        v-for="fact in model.facts"
        :key="fact.key"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3"
      >
        <div class="inline-flex items-center gap-1 text-[11px] text-[var(--text-muted)]">
          <component :is="FACT_ICONS[fact.icon]" class="h-3 w-3 shrink-0" />
          <span class="truncate">{{ fact.label }}</span>
        </div>
        <div class="mt-1 df-display text-xl" :class="fact.gold ? 'text-[var(--accent-strong)]' : 'text-[var(--text-primary)]'">
          {{ fact.value }}<small v-if="fact.unit" class="ml-0.5 text-xs font-normal text-[var(--text-muted)]">{{ fact.unit }}</small>
        </div>
      </div>

      <div v-if="model.proficiencyBonus !== null" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('dossierProficiencyBonus') }}</div>
        <div class="mt-1 df-display text-xl text-[var(--accent-strong)]">+{{ model.proficiencyBonus }}</div>
      </div>
    </div>

    <!-- Active Conditions -->
    <div v-if="model.conditions.length" class="flex flex-wrap items-center gap-1.5">
      <span class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mr-1">{{ t('dossierConditions') }}</span>
      <span
        v-for="cond in model.conditions"
        :key="cond"
        class="px-2.5 py-0.5 rounded-full border border-[var(--warning)]/45 bg-[var(--warning)]/12 text-xs text-[var(--text-primary)]"
      >
        {{ cond }}
      </span>
    </div>

    <!-- Abilities Grid -->
    <section v-if="model.abilities.length" class="space-y-2">
      <div class="flex items-center justify-between gap-2">
        <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('attributes') }}</h4>
        <button
          v-if="hasDistinctAttrLang"
          type="button"
          class="inline-flex items-center rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5 text-[10.5px] font-mono cursor-pointer"
          :aria-pressed="preferEnglishAttr"
          :title="preferEnglishAttr ? t('dossierAttrSwitchLocal') : t('dossierAttrSwitchEn')"
          @click="togglePreferEnglishAttr"
        >
          <span class="px-1.5 py-0.5 rounded" :class="!preferEnglishAttr ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'">{{ t('dossierAttrLangLocalShort') }}</span>
          <span class="px-1.5 py-0.5 rounded" :class="preferEnglishAttr ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'">{{ t('dossierAttrLangEnShort') }}</span>
        </button>
      </div>
      <div class="grid grid-cols-3 sm:grid-cols-6 gap-2">
        <div
          v-for="attr in model.abilities"
          :key="attr.key"
          class="relative rounded-xl border px-2.5 py-2.5 text-center"
          :class="attr.prime ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/30' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65'"
        >
          <Star v-if="attr.prime" class="absolute top-1.5 right-1.5 h-2.5 w-2.5 text-[var(--accent-strong)] fill-current" />
          <div class="text-[11px] text-[var(--text-muted)] truncate">{{ attr.label }}</div>
          <div class="df-display text-lg font-bold text-[var(--text-primary)] mt-0.5">{{ attr.value }}</div>
          <div
            v-if="attr.modifier !== undefined"
            class="font-mono text-[11px] font-semibold"
            :class="attr.modifier > 0 ? 'text-[var(--success)]' : attr.modifier < 0 ? 'text-[var(--danger)]' : 'text-[var(--text-muted)]'"
          >
            {{ attr.modifier > 0 ? `+${attr.modifier}` : attr.modifier }}
          </div>
        </div>
      </div>
    </section>

    <!-- Saving Throws -->
    <section v-if="model.saves.length" class="space-y-2" data-testid="full-dossier-saves">
      <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('rulesetTermSavingThrow') }}</h4>
      <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
        <div
          v-for="save in model.saves"
          :key="save.key"
          class="flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs"
          :class="save.proficient ? 'border-[var(--accent-border)]/70 bg-[var(--accent-soft)]/25' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50'"
        >
          <span class="text-[10px]" :class="save.proficient ? 'text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'">{{ save.proficient ? '●' : '○' }}</span>
          <span class="truncate text-[var(--text-primary)]">{{ save.label }}</span>
          <b class="ml-auto font-mono tabular-nums text-[var(--text-primary)]">{{ save.bonus }}</b>
        </div>
      </div>
    </section>

    <!-- Ruleset Skills (Proficient / Expertise) -->
    <section v-if="model.rulesetSkills.length" class="space-y-2" data-testid="full-dossier-skills">
      <div class="flex items-center justify-between gap-2">
        <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('skills') }}</h4>
        <span class="text-[11px] text-[var(--text-muted)]">{{ t('dossierSkillLegend') }}</span>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-1.5">
        <div
          v-for="sk in visibleRulesetSkills"
          :key="sk.key"
          class="flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs"
          :class="sk.proficient || sk.expertise ? 'border-[var(--accent-border)]/65 bg-[var(--accent-soft)]/20' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45'"
        >
          <span class="text-[10px] shrink-0" :class="sk.proficient || sk.expertise ? 'text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'">
            {{ sk.expertise ? '★' : sk.proficient ? '●' : '○' }}
          </span>
          <span class="truncate text-[var(--text-primary)]">{{ sk.label }}</span>
          <span v-if="sk.ability" class="text-[10px] font-mono uppercase text-[var(--text-muted)] shrink-0">{{ sk.ability }}</span>
          <b class="ml-auto font-mono tabular-nums text-[var(--text-primary)]">{{ sk.bonus }}</b>
        </div>
      </div>
      <ListExpandToggle
        v-if="model.rulesetSkills.length > SKILL_PREVIEW_LIMIT"
        :total="model.rulesetSkills.length"
        :expanded="skillsExpanded"
        @toggle="skillsExpanded = !skillsExpanded"
      />
    </section>

    <!-- Generic / Custom Skills -->
    <section v-if="model.genericSkills.length" class="space-y-2">
      <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] inline-flex items-center gap-1.5">
        <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('skills') }}
      </h4>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <div
          v-for="(sk, idx) in visibleGenericSkills"
          :key="`${sk.name}-${idx}`"
          class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 px-3 py-2 text-xs"
        >
          <div class="flex items-center justify-between gap-2">
            <strong class="text-[var(--text-primary)]">{{ sk.name }}</strong>
            <span v-if="sk.value !== undefined" class="font-mono font-semibold text-[var(--accent-strong)]">{{ sk.value }}</span>
          </div>
          <p v-if="sk.effect" class="mt-1 text-[11px] text-[var(--text-muted)]">{{ sk.effect }}</p>
        </div>
      </div>
      <ListExpandToggle
        v-if="model.genericSkills.length > GENERIC_SKILL_PREVIEW_LIMIT"
        :total="model.genericSkills.length"
        :expanded="genericSkillsExpanded"
        @toggle="genericSkillsExpanded = !genericSkillsExpanded"
      />
    </section>

    <!-- Class & Rule Resources -->
    <section v-if="model.resources.length" class="space-y-2">
      <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('dossierResources') }}</h4>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <div
          v-for="res in model.resources"
          :key="res.key"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3 py-2"
        >
          <div class="flex items-center justify-between text-xs">
            <span class="font-medium text-[var(--text-primary)] truncate">{{ res.label }}</span>
            <span class="font-mono text-[var(--text-secondary)]">{{ res.current }}<span v-if="res.max > 0"> / {{ res.max }}</span></span>
          </div>
          <div v-if="res.max > 0" class="mt-1.5 h-1.5 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
            <div class="h-full rounded-full" :style="{ width: `${clampPercent(res.current, res.max)}%`, background: res.colorVar }" />
          </div>
        </div>
      </div>
    </section>

    <!-- Permanent Modifiers -->
    <section v-if="model.permanentModifiers.length" class="space-y-2">
      <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('permanentModifiersTitle') }}</h4>
      <div class="space-y-1.5">
        <div
          v-for="mod in model.permanentModifiers"
          :key="mod.id"
          class="rounded-lg border border-[var(--accent-border)]/55 bg-[var(--accent-soft)]/25 px-3 py-2 text-xs flex flex-wrap items-center justify-between gap-2"
        >
          <strong class="text-[var(--text-primary)]">{{ mod.name }}</strong>
          <span class="font-mono text-[var(--accent-strong)]">{{ mod.summary }}</span>
        </div>
      </div>
    </section>
  </div>
</template>

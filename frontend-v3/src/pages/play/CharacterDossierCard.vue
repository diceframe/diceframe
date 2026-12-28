<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { BookOpen, Coins, Footprints, Heart, HelpCircle, Maximize2, Pencil, Shield, Star, Zap } from 'lucide-vue-next'
import DfPopover from '@/components/ui/DfPopover.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import HonorBadgePin from '@/components/common/HonorBadgePin.vue'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { useAttrLabelPref } from '@/composables/useAttrLabelPref'
import { resolveAttributeHelp } from '@/features/play/attributeGlossary'
import { useAppLocale } from '@/lib/i18n'
import {
  buildDossierAttrs,
  buildDossierFacts,
  buildDossierResources,
  clampPercent,
  hpToneClass,
  resolveServerLevel,
} from './characterDossier'

const props = withDefaults(defineProps<{
  player: PlayerSeat
  game: GameDetail
  ruleAttrs?: Array<Record<string, unknown>>
  sceneBackdropUrl?: string
  seatChip?: string
  canEdit?: boolean
}>(), {
  canEdit: true,
})

const emit = defineEmits<{
  edit: [player: PlayerSeat]
  expand: [player: PlayerSeat]
}>()

const { locale, t } = useAppLocale()
const { preferEnglishAttr, togglePreferEnglishAttr } = useAttrLabelPref()

const sheet = computed<Record<string, unknown>>(() => (props.player.character_sheet || {}) as Record<string, unknown>)
const level = computed(() => resolveServerLevel(props.player, props.game))
const subtitleParts = computed(() => {
  const s = props.player.character_sheet
  const parts = [s?.race, s?.class].filter((x): x is string => Boolean(x && String(x).trim()))
  if (parts.length) return parts
  const summary = props.game.table_surface?.actor_summaries?.[props.player.user_id]?.subtitle
  return summary ? summary.split('/').map(x => x.trim()).filter(Boolean) : []
})

const facts = computed(() => buildDossierFacts(props.player, props.game, t))
const resources = computed(() => buildDossierResources(props.player, props.game, t))
const attrs = computed(() => buildDossierAttrs(props.player, props.game, t, {
  ruleAttrs: props.ruleAttrs,
  preferEnglish: preferEnglishAttr.value,
  locale: locale.value,
}))
const hasDistinctAttrLang = computed(() =>
  attrs.value.some(a => a.localizedLabel !== a.englishLabel),
)
const attrColsClass = computed(() => (attrs.value.length === 4 || attrs.value.length === 8 ? 'c4' : 'c3'))

const conditions = computed<string[]>(() =>
  Array.isArray(sheet.value.conditions) ? sheet.value.conditions.map(c => String(c)).filter(Boolean) : [],
)
const permanentModifiers = computed(() => (
  Array.isArray(props.player.character_sheet?.permanent_modifiers)
    ? props.player.character_sheet.permanent_modifiers
    : []
))

const hp = computed(() => Number(props.player.character_sheet?.hp ?? 0))
const maxHp = computed(() => Number(props.player.character_sheet?.max_hp ?? 0))
const tempHp = computed(() => {
  const raw = Number(sheet.value.temp_hp ?? sheet.value.temporary_hp ?? 0)
  return Number.isFinite(raw) && raw > 0 ? raw : 0
})
const hpPct = computed(() => clampPercent(hp.value, maxHp.value))
const tempPct = computed(() => (tempHp.value > 0 && maxHp.value > 0 ? Math.min(100 - hpPct.value, clampPercent(tempHp.value, maxHp.value)) : 0))
const hpTone = computed(() => hpToneClass(hp.value, maxHp.value))

// Damage trail + hit shake when HP decreases
const trailPct = ref(hpPct.value)
const hitFlash = ref(false)
let hitTimer: number | null = null
let trailRaf = 0

watch(
  () => [props.player.user_id, hp.value, maxHp.value] as const,
  ([uid, nextHp], [prevUid, prevHp]) => {
    const nextPct = hpPct.value
    if (prevUid === uid && prevHp !== undefined && nextHp < prevHp) {
      hitFlash.value = false
      if (hitTimer !== null) window.clearTimeout(hitTimer)
      if (trailRaf) cancelAnimationFrame(trailRaf)
      trailPct.value = clampPercent(prevHp, maxHp.value)
      hitFlash.value = true
      hitTimer = window.setTimeout(() => { hitFlash.value = false }, 460)
      trailRaf = requestAnimationFrame(() => {
        trailRaf = requestAnimationFrame(() => {
          trailPct.value = nextPct
          trailRaf = 0
        })
      })
    } else {
      trailPct.value = nextPct
    }
  },
)

onBeforeUnmount(() => {
  if (hitTimer !== null) window.clearTimeout(hitTimer)
  if (trailRaf) cancelAnimationFrame(trailRaf)
})

const FACT_ICONS = {
  shield: Shield,
  zap: Zap,
  move: Footprints,
  coins: Coins,
} as const

function attrTooltip(attr: { key: string; label: string; localizedLabel: string; englishLabel: string }): string {
  const base = attr.localizedLabel !== attr.englishLabel ? `${attr.localizedLabel} (${attr.englishLabel})` : attr.label
  const help = resolveAttributeHelp(attr.key, t, props.ruleAttrs)
  return help ? `${base} — ${help}` : base
}

function factTooltip(fact: { key: string; label: string }): string {
  const help = resolveAttributeHelp(fact.key, t, props.ruleAttrs)
  return help ? `${fact.label} — ${help}` : fact.label
}
</script>

<template>
  <article class="dossier" data-testid="character-dossier-card">
    <span class="corner tl" aria-hidden="true" />
    <span class="corner tr" aria-hidden="true" />
    <span class="corner bl" aria-hidden="true" />
    <span class="corner br" aria-hidden="true" />

    <!-- Atmospheric Scene Banner -->
    <div
      class="banner"
      :class="{ fallback: !sceneBackdropUrl }"
      :style="sceneBackdropUrl ? { backgroundImage: `url('${sceneBackdropUrl}')` } : undefined"
    >
      <span v-if="seatChip" class="seat-chip">{{ seatChip }}</span>
      <div class="banner-actions">
        <button v-if="canEdit" type="button" class="icon-btn" :title="t('editCharacterSheet')" @click="emit('edit', player)">
          <Pencil class="h-3.5 w-3.5" />
        </button>
        <button type="button" class="icon-btn" :title="t('dossierExpandSheet')" @click="emit('expand', player)">
          <Maximize2 class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>

    <!-- 86px Gilded Portrait Ring + Hexagonal Level Medal -->
    <div class="identity">
      <div class="portrait-wrap">
        <button
          type="button"
          class="portrait-ring"
          :disabled="!canEdit"
          :title="canEdit ? t('changeAvatar') : player.character_name"
          @click="canEdit && emit('edit', player)"
        >
          <PortraitImage
            :portrait="player.character_sheet?.portrait"
            :rule-id="game.rule_id"
            :seed="player.user_id"
            :name="player.character_name"
            :size="80"
            class="!border-0"
          />
        </button>
        <span v-if="level !== null" class="level-medal">
          <span>
            <small>{{ t('levelLabel') }}</small>
            <b class="df-display">{{ level }}</b>
          </span>
        </span>
      </div>
      <div class="ident-text">
        <h3 class="df-display inline-flex items-center justify-center gap-1.5">
          <span>{{ player.character_name }}</span>
          <HonorBadgePin :size="20" clickable :instance-id="`dossier-${player.user_id}`" />
        </h3>
        <p v-if="subtitleParts.length">
          <template v-for="(part, idx) in subtitleParts" :key="idx">
            <i v-if="idx > 0">·</i>{{ part }}
          </template>
        </p>
      </div>
    </div>

    <div class="dossier-body">
      <!-- Server-Provided Key Facts Strip -->
      <div
        v-if="facts.length"
        class="facts"
        :class="{ single: facts.length === 1, multi: facts.length >= 3, 'odd-count': facts.length === 3 }"
      >
        <div v-for="fact in facts" :key="fact.key" class="fact" :class="{ gold: fact.gold }" :title="factTooltip(fact)">
          <span class="k">
            <component :is="FACT_ICONS[fact.icon]" class="h-3 w-3 shrink-0" />
            <span>{{ fact.label }}</span>
          </span>
          <b class="v df-display">
            {{ fact.value }}<small v-if="fact.unit">{{ fact.unit }}</small>
          </b>
        </div>
      </div>

      <!-- Hero HP Bar -->
      <div v-if="maxHp > 0" class="vital" :class="[hpTone, { 'hit-flash': hitFlash }]">
        <div class="vital-head">
          <span class="vital-label">
            <Heart class="h-3.5 w-3.5 text-[var(--danger)] fill-[var(--danger)]" />
            <span>{{ t('hpLabel') }}</span>
          </span>
          <span class="vital-num">
            <b class="df-display">{{ hp }}</b>
            <span class="font-mono">/ {{ maxHp }}</span>
            <span v-if="tempHp > 0" class="temp-chip font-mono">+{{ tempHp }} {{ t('dossierTempHp') }}</span>
          </span>
        </div>
        <div class="hp-track">
          <div class="hp-trail" :style="{ width: `${trailPct}%` }" />
          <div class="hp-fill" :style="{ width: `${hpPct}%` }" />
          <div v-if="tempPct > 0" class="hp-temp" :style="{ left: `${hpPct}%`, width: `${tempPct}%` }" />
          <div class="hp-ticks" />
        </div>
      </div>

      <!-- Dynamic Rule Resources (Pips for max <= 8, Glowing Bar otherwise) -->
      <div v-if="resources.length" class="res-grid">
        <div
          v-for="res in resources"
          :key="res.key"
          class="res"
          :class="{ wide: res.wide }"
          :style="{ '--res': res.colorVar }"
        >
          <div class="res-head">
            <span class="n">{{ res.label }}</span>
            <span class="v font-mono">{{ res.current }}<span v-if="res.max > 0"> / {{ res.max }}</span></span>
          </div>
          <div v-if="res.max > 0 && res.max <= 8" class="pips">
            <span v-for="i in res.max" :key="i" class="pip" :class="{ on: i <= res.current }" />
          </div>
          <div v-else-if="res.max > 0" class="res-bar">
            <i :style="{ width: `${clampPercent(res.current, res.max)}%` }" />
          </div>
        </div>
      </div>

      <!-- Active Conditions -->
      <div v-if="conditions.length" class="conds">
        <span v-for="cond in conditions" :key="cond" class="cond neutral">{{ cond }}</span>
      </div>

      <!-- Adaptive 3-col / 4-col Attributes -->
      <template v-if="attrs.length">
        <div class="sec-title">
          <span>{{ t('attributes') }}</span>
          <DfPopover align="start" width="w-64">
            <template #trigger>
              <button
                type="button"
                class="h-4 w-4 rounded-full grid place-items-center text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer"
                :title="t('attrGlossaryTitle')"
              >
                <HelpCircle class="h-3.5 w-3.5" />
              </button>
            </template>
            <div class="space-y-1.5 text-[11.5px] leading-relaxed">
              <strong class="block text-[var(--text-primary)]">{{ t('attrGlossaryTitle') }}</strong>
              <p class="text-[var(--text-secondary)]">{{ t('attrGlossaryLead') }}</p>
              <ul class="space-y-1 pt-1 border-t border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)] max-h-44 overflow-y-auto">
                <li v-for="a in attrs" :key="`help-${a.key}`">
                  <strong class="text-[var(--text-primary)]">{{ a.label }}</strong>: {{ resolveAttributeHelp(a.key, t, props.ruleAttrs) || t('attrHelpUnavailable') }}
                </li>
              </ul>
            </div>
          </DfPopover>
          <span class="sec-line" aria-hidden="true" />
          <button
            v-if="hasDistinctAttrLang"
            type="button"
            class="attr-lang-toggle font-mono"
            :aria-pressed="preferEnglishAttr"
            :title="preferEnglishAttr ? t('dossierAttrSwitchLocal') : t('dossierAttrSwitchEn')"
            data-testid="dossier-attr-lang-toggle"
            @click="togglePreferEnglishAttr"
          >
            <span :class="{ on: !preferEnglishAttr }">{{ t('dossierAttrLangLocalShort') }}</span>
            <span :class="{ on: preferEnglishAttr }">{{ t('dossierAttrLangEnShort') }}</span>
          </button>
        </div>
        <div class="attrs" :class="attrColsClass">
          <div
            v-for="attr in attrs"
            :key="attr.key"
            class="attr"
            :class="{ prime: attr.prime }"
            :title="attrTooltip(attr)"
          >
            <Star v-if="attr.prime" class="prime-star h-2.5 w-2.5 fill-current" />
            <span class="k" :class="{ 'font-mono': preferEnglishAttr }">{{ attr.label }}</span>
            <b class="v df-display">{{ attr.value }}</b>
            <span
              v-if="attr.modifier !== undefined"
              class="mod font-mono"
              :class="{ pos: attr.modifier > 0, neg: attr.modifier < 0 }"
            >
              {{ attr.modifier > 0 ? `+${attr.modifier}` : attr.modifier }}
            </span>
            <span class="meter"><i :style="{ width: `${attr.percent}%` }" /></span>
          </div>
        </div>
      </template>
      <!-- Permanent Ability Modifiers (from studied manuals/tomes) -->
      <template v-if="permanentModifiers.length">
        <div class="sec-title">
          <span>{{ t('permanentModifiersTitle') }}</span>
          <span class="sec-line" aria-hidden="true" />
        </div>
        <div class="space-y-1.5" data-testid="dossier-permanent-modifiers">
          <div
            v-for="mod in permanentModifiers"
            :key="mod.id"
            class="rounded-lg border border-[var(--accent-border)]/55 bg-[var(--accent-soft)]/35 px-2.5 py-1.5 text-[11px] flex flex-wrap items-center justify-between gap-1.5"
          >
            <strong class="font-semibold text-[var(--text-primary)]">{{ mod.name || mod.source_ref }}</strong>
            <span class="font-mono text-[var(--accent-strong)]">
              {{ mod.effects.map(e => `${e.ability_name || e.ability} ${e.bonus >= 0 ? `+${e.bonus}` : e.bonus}${e.before != null && e.after != null ? ` (${e.before}→${e.after})` : ''}`).join(' · ') }}
            </span>
          </div>
        </div>
      </template>

      <button
        type="button"
        class="mt-1 w-full h-8 rounded-lg border border-[var(--accent-border)]/65 bg-[var(--accent-soft)]/35 hover:bg-[var(--accent-soft)]/60 text-[11.5px] font-semibold text-[var(--accent-strong)] inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
        data-testid="dossier-open-full-btn"
        @click="emit('expand', player)"
      >
        <BookOpen class="h-3.5 w-3.5 shrink-0" />
        <span>{{ t('dossierOpenFullSheet') }}</span>
      </button>
    </div>
  </article>
</template>

<style scoped src="./characterDossier.css" />

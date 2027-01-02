<script setup lang="ts">
import { computed } from 'vue'
import {
  ArrowUp,
  Backpack,
  EyeOff,
  Flag,
  Flame,
  Footprints,
  Heart,
  LogOut,
  Shield,
  Sparkles,
  Swords,
  Wand2,
  Wind,
  Zap,
} from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'
import type { CombatActionCard, CombatActionCardIcon } from './combatActionCards'

const props = withDefaults(defineProps<{
  card: CombatActionCard
  selected?: boolean
  offset?: number
  stepDeg?: number
  compact?: boolean
}>(), {
  selected: false,
  offset: 0,
  stepDeg: 2.0,
  compact: false,
})

const emit = defineEmits<{
  pick: [card: CombatActionCard]
}>()

const { t } = useAppLocale()

const ICON_MAP: Record<CombatActionCardIcon, unknown> = {
  swords: Swords,
  sparkles: Sparkles,
  wand: Wand2,
  footprints: Footprints,
  backpack: Backpack,
  shield: Shield,
  heart: Heart,
  arrow_up: ArrowUp,
  wind: Wind,
  eye_off: EyeOff,
  escape: LogOut,
  flag: Flag,
  zap: Zap,
  flame: Flame,
}

const iconComp = computed(() => ICON_MAP[props.card.icon] || Sparkles)

const costLabel = computed(() => {
  switch (props.card.cost) {
    case 'action': return t('combatActionEcon')
    case 'bonus_action': return t('combatBonusEcon')
    case 'reaction': return t('combatReactionEcon')
    case 'movement': return t('combatHandCostMove')
    default: return t('combatHandCostFree')
  }
})

const categoryLabel = computed(() => {
  if (props.card.categoryLabel) return props.card.categoryLabel
  switch (props.card.tone) {
    case 'attack': return t('combatHandCategoryAttack')
    case 'spell': return t('combatHandCategorySpell')
    case 'move': return t('combatHandCategoryMove')
    case 'item': return t('combatHandCategoryItem')
    case 'feature': return t('combatHandCategoryFeature')
    case 'special': return t('combatHandCategorySpecial')
    case 'urgent': return t('combatHandCategoryUrgent')
    case 'end': return t('combatHandCategoryEnd')
    default: return t('combatHandCategoryBasic')
  }
})

const ariaLabel = computed(() => {
  const parts = [categoryLabel.value, props.card.title, costLabel.value]
  if (props.card.subtitle) parts.push(props.card.subtitle)
  if (props.card.hitBonusText) parts.push(props.card.hitBonusText)
  if (props.card.disabled && props.card.disabledReason) parts.push(props.card.disabledReason)
  return parts.join(' · ')
})

const slotStyle = computed(() => ({
  '--card-rot': `${(props.offset * props.stepDeg).toFixed(2)}deg`,
  '--card-ty': `${(props.offset * props.offset * 2.1).toFixed(1)}px`,
}))
</script>

<template>
  <div class="hand-card-slot" :class="{ 'is-compact': compact }" :style="slotStyle">
    <button
      type="button"
      class="hand-card-face group relative flex flex-col text-left rounded-[14px] border select-none cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-strong)]"
      :class="[
        `tone-${card.tone}`,
        `cost-${card.cost}`,
        {
          'is-selected': selected,
          'is-disabled': card.disabled,
          'is-urgent': card.urgent,
          'is-group': card.isGroup,
        },
      ]"
      :aria-pressed="selected ? 'true' : undefined"
      :aria-disabled="card.disabled ? 'true' : undefined"
      :aria-label="ariaLabel"
      :title="card.disabled && card.disabledReason ? card.disabledReason : undefined"
      :data-card-id="card.id"
      :data-card-kind="card.kind"
      :data-testid="`hand-card-${card.id}`"
      @click="emit('pick', card)"
    >
      <!-- Compositor-only border/face shimmer sweep -->
      <span class="hand-card-foil" aria-hidden="true" />

      <!-- Top Category Ribbon -->
      <span class="hand-card-ribbon" aria-hidden="true">
        {{ categoryLabel }}
      </span>

      <!-- Delicate Corner Brackets -->
      <span class="hand-card-corner hand-card-corner-tl" aria-hidden="true" />
      <span class="hand-card-corner hand-card-corner-br" aria-hidden="true" />

      <!-- Card Body -->
      <div class="hand-card-body flex flex-col flex-1 min-h-0 min-w-0">
        <!-- Top Info Row: Solid Cost Pill + Range/Count Badge -->
        <div class="flex items-center justify-between gap-1 w-full min-w-0 shrink-0">
          <span class="hand-cost-pill inline-flex items-center px-1.5 py-0.5 rounded-full text-[9px] font-bold tracking-wide leading-none whitespace-nowrap shrink-0">
            {{ costLabel }}
          </span>
          <span
            v-if="card.badge"
            class="hand-badge inline-flex items-center px-1.5 py-0.5 rounded-full text-[9px] font-mono font-semibold leading-none whitespace-nowrap truncate max-w-[66px]"
          >
            {{ card.badge }}
          </span>
        </div>

        <!-- Central Sunken Art Well -->
        <div class="hand-art-well shrink-0">
          <component :is="iconComp" class="hand-art-icon w-6 h-6 md:w-7 md:h-7" aria-hidden="true" />
        </div>

        <!-- Lower Info Zone: Name + Core Damage/Metric + Hit Bonus -->
        <div class="flex flex-col gap-0.5 min-w-0 shrink-0">
          <div class="text-[11px] md:text-[12px] font-bold leading-[1.18] text-[var(--text-primary)] line-clamp-2 md:line-clamp-1">
            {{ card.title }}
          </div>
          <div
            v-if="card.subtitle"
            class="hand-metric text-[10px] md:text-[10.5px] font-mono font-semibold leading-tight truncate"
          >
            {{ card.subtitle }}
          </div>
          <div
            v-if="card.hitBonusText"
            class="text-[9.5px] md:text-[10px] font-mono leading-tight text-[var(--text-secondary)] truncate"
          >
            {{ card.hitBonusText }}
          </div>
        </div>

        <!-- Bottom Hint / Refusal Reason -->
        <div
          class="mt-auto pt-0.5 text-[9px] md:text-[9.5px] leading-[1.26] line-clamp-1 md:line-clamp-2"
          :class="card.disabled ? 'text-[var(--danger)] font-medium' : 'text-[var(--text-muted)]'"
        >
          {{ card.summary }}
        </div>
      </div>
    </button>
  </div>
</template>

<style scoped>
/* Desktop: elastic overlapping fan slots (zero scrollbars even with 8-10 cards) */
.hand-card-slot {
  position: relative;
  flex: 0 1 140px;
  min-width: 78px;
  height: 198px;
  display: flex;
  justify-content: center;
  align-items: flex-end;
  transform: translateX(var(--spread, 0px));
  transition: transform 0.2s cubic-bezier(0.22, 1, 0.36, 1);
}

.hand-card-slot:has(> .hand-card-face:is(:hover, :focus-visible)) { z-index: 30; }
.hand-card-slot:has(> .hand-card-face.is-selected) { z-index: 24; }
.hand-card-slot:has(~ .hand-card-slot > .hand-card-face.is-selected) { --spread: -20px; }
.hand-card-slot:has(> .hand-card-face.is-selected) ~ .hand-card-slot { --spread: 20px; }
.hand-card-slot:has(~ .hand-card-slot > .hand-card-face:is(:hover, :focus-visible)) { --spread: -28px; }
.hand-card-slot:has(> .hand-card-face:is(:hover, :focus-visible)) ~ .hand-card-slot { --spread: 28px; }

.hand-card-face {
  --card-accent: var(--accent);
  --card-soft: var(--accent-soft);
  --ribbon-h: 18px;
  position: relative;
  width: 132px;
  height: 184px;
  flex-shrink: 0;
  background:
    radial-gradient(ellipse 115% 58% at 50% -12%, color-mix(in srgb, var(--card-accent) 18%, transparent), transparent 62%),
    linear-gradient(180deg, color-mix(in srgb, var(--bg-elevated) 96%, var(--card-accent) 4%) 0%, color-mix(in srgb, var(--bg-surface-1) 96%, var(--bg-canvas) 4%) 100%);
  border-color: color-mix(in srgb, var(--card-accent) 26%, var(--border-default));
  box-shadow: 0 12px 26px -12px color-mix(in srgb, var(--overlay-scrim-deep) 78%, transparent), 0 2px 6px -2px color-mix(in srgb, var(--overlay-scrim-deep) 55%, transparent), inset 0 1px 0 var(--frame-inner-ring);
  transform: translateY(var(--card-ty, 0px)) rotate(var(--card-rot, 0deg));
  transform-origin: bottom center;
  transition: transform 0.2s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.16s ease, box-shadow 0.2s ease, filter 0.18s ease;
}

/* Shimmer foil strip (GPU transform-only, no repaint cost) */
.hand-card-foil {
  position: absolute;
  inset: 0;
  border-radius: 13px;
  overflow: hidden;
  pointer-events: none;
  opacity: 0;
  transition: opacity 0.22s ease;
}

.hand-card-foil::after {
  content: '';
  position: absolute;
  inset: 0;
  width: 220%;
  background: linear-gradient(
    108deg,
    transparent 38%,
    color-mix(in srgb, var(--card-accent) 26%, transparent) 49%,
    transparent 60%
  );
  transform: translateX(-95%);
}

.hand-card-face:hover:not(.is-disabled) .hand-card-foil,
.hand-card-face.is-selected .hand-card-foil {
  opacity: 1;
}

.hand-card-face:hover:not(.is-disabled) .hand-card-foil::after {
  animation: hand-foil-sweep 0.9s cubic-bezier(0.22, 1, 0.36, 1) forwards;
}

@keyframes hand-foil-sweep {
  from { transform: translateX(-95%); }
  to { transform: translateX(42%); }
}

/* Crisp top-edge stacked-deck shadows (always painted strictly outside the card border, zero bleed-through) */
.hand-card-face.is-group {
  box-shadow:
    0 -4px 0 -2px color-mix(in srgb, var(--bg-surface-2) 96%, var(--card-accent) 4%),
    0 -5px 0 -2px color-mix(in srgb, var(--card-accent) 40%, var(--border-default)),
    0 -9px 0 -5px color-mix(in srgb, var(--bg-surface-1) 92%, var(--card-accent) 8%),
    0 -10px 0 -5px color-mix(in srgb, var(--card-accent) 28%, var(--border-default)),
    0 12px 26px -12px color-mix(in srgb, var(--overlay-scrim-deep) 78%, transparent),
    inset 0 1px 0 var(--frame-inner-ring);
}

/* Top colored category ribbon */
.hand-card-ribbon {
  height: var(--ribbon-h);
  width: 100%;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 13px 13px 0 0;
  border-bottom: 1px solid color-mix(in srgb, var(--card-accent) 36%, transparent);
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--card-accent) 34%, var(--bg-elevated)) 0%,
    color-mix(in srgb, var(--card-accent) 16%, var(--bg-surface-1)) 100%
  );
  color: color-mix(in srgb, var(--card-accent) 52%, var(--text-primary));
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  line-height: 1;
}

/* Delicate inner corner brackets */
.hand-card-corner {
  position: absolute;
  width: 11px;
  height: 11px;
  pointer-events: none;
  border-color: color-mix(in srgb, var(--card-accent) 52%, transparent);
}

.hand-card-corner-tl {
  top: calc(var(--ribbon-h) + 5px);
  left: 6px;
  border-top: 1px solid color-mix(in srgb, var(--card-accent) 52%, transparent);
  border-left: 1px solid color-mix(in srgb, var(--card-accent) 52%, transparent);
}

.hand-card-corner-br {
  bottom: 5px;
  right: 6px;
  border-bottom: 1px solid color-mix(in srgb, var(--card-accent) 52%, transparent);
  border-right: 1px solid color-mix(in srgb, var(--card-accent) 52%, transparent);
}

.hand-card-body {
  padding: 7px 9px 8px;
  gap: 5px;
}

/* Central sunken art well */
.hand-art-well {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  height: 46px;
  border-radius: 9px;
  border: 1px solid color-mix(in srgb, var(--card-accent) 28%, var(--border-subtle));
  background: radial-gradient(circle at 50% 42%, color-mix(in srgb, var(--card-accent) 26%, transparent), transparent 72%), color-mix(in srgb, var(--bg-surface-2) 86%, var(--bg-canvas) 14%);
  box-shadow: inset 0 0 18px color-mix(in srgb, var(--card-accent) 16%, transparent);
}

.hand-art-icon {
  color: var(--card-accent);
  filter: drop-shadow(0 2px 6px color-mix(in srgb, var(--card-accent) 40%, transparent));
  transition: transform 0.2s cubic-bezier(0.22, 1, 0.36, 1);
}

.hand-card-face:hover:not(.is-disabled) .hand-art-icon {
  transform: scale(1.1);
}

/* Tone accents (strictly semantic tokens) */
.hand-card-face.tone-attack { --card-accent: var(--warning); --card-soft: var(--warning-soft); }
.hand-card-face.tone-spell { --card-accent: var(--info); --card-soft: var(--info-soft); }
.hand-card-face.tone-move { --card-accent: var(--success); --card-soft: var(--success-soft); }
.hand-card-face.tone-item { --card-accent: var(--accent); --card-soft: var(--accent-soft); }
.hand-card-face.tone-feature { --card-accent: var(--accent-strong); --card-soft: var(--accent-soft); }
.hand-card-face.tone-special { --card-accent: var(--info); --card-soft: var(--info-soft); }
.hand-card-face.tone-basic { --card-accent: var(--text-secondary); --card-soft: var(--bg-surface-2); }
.hand-card-face.tone-urgent {
  --card-accent: var(--danger);
  --card-soft: var(--danger-soft);
  border-color: color-mix(in srgb, var(--danger) 58%, var(--border-default));
}
.hand-card-face.tone-end {
  --card-accent: var(--accent-strong);
  --card-soft: var(--accent-soft);
  border-style: dashed;
}

.hand-cost-pill {
  background: color-mix(in srgb, var(--card-accent) 22%, var(--bg-surface-1));
  color: color-mix(in srgb, var(--card-accent) 60%, var(--text-primary));
  border: 1px solid color-mix(in srgb, var(--card-accent) 44%, transparent);
}

.hand-badge {
  background: color-mix(in srgb, var(--bg-surface-2) 88%, transparent);
  color: var(--text-secondary);
  border: 1px solid var(--border-subtle);
}

.hand-metric {
  color: color-mix(in srgb, var(--card-accent) 68%, var(--text-primary));
}

.hand-card-face:hover:not(.is-disabled),
.hand-card-face:focus-visible {
  transform: translateY(-28px) rotate(0deg) scale(1.06);
  border-color: color-mix(in srgb, var(--card-accent) 78%, var(--border-strong));
  box-shadow:
    0 22px 34px -12px color-mix(in srgb, var(--card-accent) 42%, transparent),
    0 0 0 1px color-mix(in srgb, var(--card-accent) 32%, transparent),
    inset 0 1px 0 var(--frame-inner-ring);
}

.hand-card-face.is-selected {
  transform: translateY(-20px) rotate(0deg) scale(1.04);
  border-color: var(--accent-strong);
  box-shadow:
    0 0 0 2px var(--accent-soft),
    0 22px 36px -12px color-mix(in srgb, var(--accent) 48%, transparent),
    inset 0 1px 0 var(--frame-inner-ring);
}

/* Dim unavailable cards without opacity so overlapping neighbours never bleed through */
.hand-card-face.is-disabled {
  filter: brightness(0.72) saturate(0.46);
  border-style: solid;
}

.hand-card-face.is-disabled .hand-card-corner {
  opacity: 0.4;
}

.hand-card-face.is-disabled:hover {
  transform: translateY(-10px) rotate(0deg);
  filter: brightness(0.88) saturate(0.68);
}

/* Compact strip (split-pane / drawer) and mobile (<768px): non-overlapping portrait cards */
.hand-card-slot.is-compact { flex: 0 0 auto; min-width: auto; height: auto; transform: none; scroll-snap-align: start; }
.hand-card-slot.is-compact > .hand-card-face { --ribbon-h: 16px; width: 108px; height: 148px; transform: none; }
.hand-card-slot.is-compact .hand-card-body { padding: 4px 7px 5px; gap: 3px; }
.hand-card-slot.is-compact .hand-art-well { height: 32px; border-radius: 7px; }
.hand-card-slot.is-compact > .hand-card-face:hover:not(.is-disabled),
.hand-card-slot.is-compact > .hand-card-face.is-selected { transform: translateY(-3px); }

@media (max-width: 767px) {
  .hand-card-slot { flex: 0 0 auto; min-width: auto; height: auto; transform: none; scroll-snap-align: start; }
  .hand-card-face { --ribbon-h: 16px; width: 112px; height: 154px; transform: none; }
  .hand-card-body { padding: 4px 7px 5px; gap: 3px; }
  .hand-art-well { height: 32px; border-radius: 7px; }
  .hand-card-face:hover:not(.is-disabled), .hand-card-face.is-selected { transform: translateY(-3px); }
}

@media (prefers-reduced-motion: reduce) {
  .hand-card-slot,
  .hand-card-face,
  .hand-art-icon,
  .hand-card-foil {
    transition: none;
  }

  .hand-card-face,
  .hand-card-face:hover:not(.is-disabled),
  .hand-card-face.is-selected,
  .hand-card-face.is-disabled:hover {
    transform: none;
  }

  .hand-card-face:hover:not(.is-disabled) .hand-card-foil::after {
    animation: none;
  }
}
</style>

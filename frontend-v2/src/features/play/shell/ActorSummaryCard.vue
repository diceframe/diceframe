<script setup lang="ts">
import { computed } from 'vue'
import type { Player, RuleMeta, TableActorSummary } from '@/api/types'
import { buildSpecialStats, primaryResourceList } from '@/utils/play'
import { getResourceValue } from '@/utils/ruleSchema'
import PortraitImage from '@/components/PortraitImage.vue'

const props = defineProps<{
  player: Player
  summary?: TableActorSummary | null
  ruleMeta?: RuleMeta | null
  isSelf?: boolean
  statusLabel?: string
  statusTone?: 'ready' | 'away' | 'default'
}>()

const resolved = computed<TableActorSummary>(() => {
  if (props.summary) return props.summary
  const sheet = props.player.character_sheet || {}
  const hp = getResourceValue(sheet, 'hp')
  const hasHp = hp.max > 0 || hp.current > 0
  const specials = buildSpecialStats(sheet, props.ruleMeta?.rule_special_stats)
  const primaries = primaryResourceList(sheet, props.ruleMeta)
  return {
    subtitle: [sheet.race, sheet.class].filter(Boolean).join(' · '),
    primary_vital: hasHp ? { key: 'hp', label: 'HP', current: hp.current, max: hp.max, tone: 'hp' } : null,
    summary_stats: specials.slice(0, 3).map(s => ({
      key: s.key,
      label: s.name,
      value: s.max > 0 ? `${s.current}/${s.max}` : String(s.current),
    })),
    resource_chips: primaries.slice(0, 3),
  }
})

const vitalPct = computed(() => {
  const vital = resolved.value.primary_vital
  if (!vital || vital.max <= 0) return 0
  return Math.max(0, Math.min(100, Math.round((vital.current / vital.max) * 100)))
})
</script>

<template>
  <article class="df-actor-card" :class="{ 'is-self': props.isSelf }">
    <header class="df-actor-card__head">
      <span class="df-actor-card__portrait">
        <PortraitImage
          :portrait="props.player.character_sheet?.portrait"
          :rule-id="props.ruleMeta?.rule_id"
          :seed="props.player.user_id"
          :name="props.player.character_name"
          :size="40"
        />
      </span>
      <div class="df-actor-card__meta">
        <div class="df-actor-card__title-row">
          <strong class="df-actor-card__name">{{ props.player.character_name || props.player.user_id }}</strong>
          <span v-if="resolved.level" class="df-actor-card__level">Lv.{{ resolved.level }}</span>
        </div>
        <div class="df-actor-card__sub-row">
          <span v-if="resolved.subtitle" class="df-actor-card__sub">{{ resolved.subtitle }}</span>
          <span
            v-if="props.statusLabel"
            class="df-actor-card__status"
            :class="`is-${props.statusTone || 'default'}`"
          >
            {{ props.statusLabel }}
          </span>
        </div>
      </div>
      <div v-if="$slots.trailing" class="df-actor-card__trailing">
        <slot name="trailing" />
      </div>
    </header>

    <div v-if="resolved.primary_vital" class="df-actor-card__vital">
      <span class="df-actor-card__vital-label">{{ resolved.primary_vital.label }}</span>
      <div class="df-actor-card__vital-track">
        <div class="df-actor-card__vital-fill df-bar-ease" :style="{ width: `${vitalPct}%` }" />
      </div>
      <span class="df-actor-card__vital-num">
        {{ resolved.primary_vital.current }}<template v-if="resolved.primary_vital.max">/{{ resolved.primary_vital.max }}</template>
      </span>
    </div>

    <div v-if="resolved.summary_stats.length" class="df-actor-card__tiles">
      <div v-for="stat in resolved.summary_stats" :key="stat.key" class="df-actor-card__tile">
        <span class="df-actor-card__tile-label">{{ stat.label }}</span>
        <strong class="df-actor-card__tile-value">{{ stat.value }}</strong>
      </div>
    </div>

    <div v-if="resolved.resource_chips.length" class="df-actor-card__chips">
      <span v-for="chip in resolved.resource_chips" :key="chip.key" class="df-actor-card__chip">
        {{ chip.label }} {{ chip.current }}<template v-if="chip.max">/{{ chip.max }}</template>
      </span>
    </div>
  </article>
</template>

<style scoped>
.df-actor-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  border-radius: var(--df-radius-md);
  border: 1px solid var(--df-border-soft);
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--df-surface-2) 76%, var(--df-surface-1)),
    var(--df-surface-1)
  );
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.22);
}

.df-actor-card.is-self {
  border-color: color-mix(in srgb, var(--df-accent) 56%, var(--df-border-soft));
  box-shadow:
    0 0 0 1px color-mix(in srgb, var(--df-accent) 18%, transparent),
    0 6px 18px rgba(0, 0, 0, 0.28);
}

.df-actor-card__head {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr) auto;
  align-items: center;
  gap: 9px;
}

.df-actor-card__portrait {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  border-radius: 8px;
  overflow: hidden;
  border: 1.5px solid color-mix(in srgb, var(--df-accent) 62%, var(--df-border-soft));
  background: var(--df-control-bg);
}

.df-actor-card__meta {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.df-actor-card__title-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.df-actor-card__name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: var(--df-text);
}

.df-actor-card__level {
  flex: none;
  font-size: 10px;
  font-family: var(--df-font-mono);
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--df-control-bg);
  border: 1px solid var(--df-border-soft);
  color: var(--df-accent-strong);
}

.df-actor-card__sub-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 10.5px;
  color: var(--df-text-muted);
}

.df-actor-card__sub {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.df-actor-card__status {
  flex: none;
  color: var(--df-interactive-strong);
}
.df-actor-card__status.is-ready { color: var(--df-success-strong); }
.df-actor-card__status.is-away { color: var(--df-text-muted); }

.df-actor-card__vital {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 7px;
}

.df-actor-card__vital-label {
  font-size: 10px;
  font-weight: 700;
  color: var(--df-text-muted);
}

.df-actor-card__vital-track {
  height: 5px;
  border-radius: 999px;
  overflow: hidden;
  background: var(--df-control-bg);
}

.df-actor-card__vital-fill {
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, var(--df-success), var(--df-success-strong));
}

.df-actor-card__vital-num {
  font-family: var(--df-font-mono);
  font-size: 11px;
  color: var(--df-text-secondary);
}

.df-actor-card__tiles {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(56px, 1fr));
  gap: 5px;
}

.df-actor-card__tile {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 1px;
  padding: 5px 4px;
  border-radius: 6px;
  background: var(--df-control-bg);
  border: 1px solid color-mix(in srgb, var(--df-border-soft) 72%, transparent);
}

.df-actor-card__tile-label {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 9.5px;
  color: var(--df-text-muted);
}

.df-actor-card__tile-value {
  font-family: var(--df-font-mono);
  font-size: 12.5px;
  color: var(--df-text);
}

.df-actor-card__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.df-actor-card__chip {
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 10px;
  background: var(--df-control-bg);
  border: 1px solid var(--df-border-soft);
  color: var(--df-text-secondary);
}
</style>

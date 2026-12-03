<script setup lang="ts">
import { computed } from 'vue'
import type { CharacterPortrait } from '@/api/types'
import PortraitImage from '@/components/PortraitImage.vue'
import GameGlyph from '@/components/icons/GameGlyph.vue'
import { characterCenterCopy } from './copy'

const props = defineProps<{
  name: string
  ruleLabel: string
  classSummary: string
  level: number
  hp: number
  maxHp: number
  armorClass: string | number
  initiative: string
  speed: string
  passivePerception: number
  portrait?: CharacterPortrait | null
  showQuickRest?: boolean
  zh: boolean
}>()

const emit = defineEmits<{
  'go-rest': []
}>()

const copy = computed(() => characterCenterCopy(props.zh))

const hpPercent = computed(() => {
  if (props.maxHp <= 0) return 0
  return Math.min(100, Math.max(0, Math.round((props.hp / props.maxHp) * 100)))
})

const hpTone = computed(() => {
  if (hpPercent.value <= 25) return 'critical'
  if (hpPercent.value <= 55) return 'warn'
  return 'healthy'
})
</script>

<template>
  <header class="center-hero" data-testid="character-hero">
    <div class="hero-identity">
      <div class="hero-avatar">
        <PortraitImage :portrait="portrait" :name="name" :size="56" />
      </div>
      <div class="hero-copy">
        <span class="hero-rule">{{ ruleLabel }}</span>
        <h2>{{ name || copy.unnamed }}</h2>
        <p class="hero-sub">Lv.{{ level }} · {{ classSummary }}</p>
        <div class="hero-hp-bar" :title="`${hp} / ${maxHp} HP`">
          <div class="hero-hp-track">
            <i :class="`is-${hpTone}`" :style="{ width: `${hpPercent}%` }" />
          </div>
          <span class="hero-hp-text">HP {{ hp }}/{{ maxHp }}</span>
        </div>
      </div>
    </div>

    <div class="hero-right">
      <div class="hero-quick-stats">
        <span class="hero-pill"><GameGlyph name="shield" :size="13" /><small>AC</small><b>{{ armorClass }}</b></span>
        <span class="hero-pill"><GameGlyph name="hourglass" :size="13" /><small>{{ copy.init }}</small><b>{{ initiative }}</b></span>
        <span class="hero-pill"><GameGlyph name="boots" :size="13" /><small>{{ copy.speed }}</small><b>{{ speed }}</b></span>
        <span class="hero-pill"><GameGlyph name="eye" :size="13" /><small>{{ copy.passivePerception }}</small><b>{{ passivePerception }}</b></span>
      </div>
      <button
        v-if="showQuickRest"
        type="button"
        class="hero-rest-btn"
        data-testid="hero-go-rest"
        @click="emit('go-rest')"
      ><GameGlyph name="heal" :size="13" /><span>{{ copy.goRest }}</span></button>
    </div>
  </header>
</template>

<style scoped>
.center-hero {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 10px 12px;
  border: 1px solid var(--df-border-soft);
  border-radius: 14px;
  background: color-mix(in srgb, var(--df-surface-1) 92%, var(--df-accent) 6%);
}

.hero-identity {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.hero-avatar {
  flex: none;
  width: 56px;
  height: 56px;
  border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 45%, var(--df-border-soft));
  background: color-mix(in srgb, var(--df-accent) 14%, var(--df-surface-2));
  display: grid;
  place-items: center;
  overflow: hidden;
  font: 700 22px/1 Georgia, serif;
  color: var(--df-accent-strong);
}

.hero-avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.hero-copy {
  display: grid;
  gap: 3px;
  min-width: 0;
}

.hero-rule {
  color: var(--df-accent);
  font-size: 11px;
  letter-spacing: .12em;
  text-transform: uppercase;
}

.hero-copy h2 {
  margin: 0;
  font: 700 clamp(20px, 2.2vw, 26px)/1.15 Georgia, serif;
}

.hero-sub {
  margin: 0;
  color: var(--df-text-muted);
  font-size: 12px;
}

.hero-hp-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 2px;
}

.hero-hp-track {
  width: 132px;
  height: 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--df-text) 14%, transparent);
  overflow: hidden;
}

.hero-hp-track i {
  display: block;
  height: 100%;
  border-radius: inherit;
  transition: width .2s ease;
}

.hero-hp-track i.is-healthy { background: var(--df-success-strong, #4caf50); }
.hero-hp-track i.is-warn { background: var(--df-warning, #e0a34a); }
.hero-hp-track i.is-critical { background: var(--df-danger-strong, #d9534f); }

.hero-hp-text {
  font-size: 11px;
  font-weight: 700;
  color: var(--df-text-secondary);
  font-variant-numeric: tabular-nums;
}

.hero-right {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.hero-quick-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.hero-pill {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  padding: 5px 9px;
  border: 1px solid var(--df-border-soft);
  border-radius: 10px;
  background: var(--df-surface-2);
  font-size: 12px;
}

.hero-pill small {
  color: var(--df-text-muted);
  font-size: 10px;
}

.hero-pill b {
  color: var(--df-text);
  font-variant-numeric: tabular-nums;
}

.hero-rest-btn {
  min-height: 34px;
  padding: 0 12px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 55%, var(--df-border-soft));
  border-radius: 999px;
  background: color-mix(in srgb, var(--df-accent) 14%, var(--df-surface-2));
  color: var(--df-accent-strong);
  font: 600 12px/1 inherit;
  cursor: pointer;
}

.hero-rest-btn:hover {
  background: color-mix(in srgb, var(--df-accent) 24%, var(--df-surface-2));
}
</style>

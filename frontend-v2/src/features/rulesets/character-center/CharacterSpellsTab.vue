<script setup lang="ts">
import { computed } from 'vue'
import { characterCenterCopy } from './copy'

export interface SpellSlotRow {
  level: string
  current: number
  maximum: number
}

export interface FeatSpellRow {
  feat: string
  ability: string
  cantrips: string[]
  spell: string
  freeCastUsed: boolean
}

const props = defineProps<{
  abilityLabel: string
  spellAttackBonus: number
  spellSaveDc: string | number
  spellSlotRows: SpellSlotRow[]
  cantrips: string[]
  preparedSpells: string[]
  featSpellRows: FeatSpellRow[]
  zh: boolean
}>()

const copy = computed(() => characterCenterCopy(props.zh))
const formattedAttackBonus = computed(() => (
  props.spellAttackBonus >= 0 ? `+${props.spellAttackBonus}` : String(props.spellAttackBonus)
))
</script>

<template>
  <div class="center-panel read-only-panel spells-panel" data-testid="character-spells-tab">
    <p class="locked-note">{{ copy.spellsLockedNote }}</p>

    <dl v-if="abilityLabel && abilityLabel !== '—'">
      <div><dt>{{ copy.spellAbility }}</dt><dd>{{ abilityLabel }}</dd></div>
      <div><dt>{{ copy.spellAttack }}</dt><dd>{{ formattedAttackBonus }}</dd></div>
      <div><dt>{{ copy.spellSaveDc }}</dt><dd>{{ spellSaveDc }}</dd></div>
    </dl>

    <section v-if="spellSlotRows.length" class="resource-section">
      <div class="section-heading">
        <h3>{{ copy.spellSlots }}</h3>
        <span>{{ copy.currentMax }}</span>
      </div>
      <div class="spell-slot-grid">
        <article v-for="slot in spellSlotRows" :key="slot.level" class="spell-slot-card">
          <small>{{ copy.slotLevel(slot.level) }}</small>
          <strong>{{ slot.current }} <span>/ {{ slot.maximum }}</span></strong>
          <div class="slot-meter" aria-hidden="true"><i :style="{ width: `${slot.maximum ? Math.min(100, Math.max(0, slot.current / slot.maximum * 100)) : 0}%` }"></i></div>
        </article>
      </div>
    </section>

    <template v-if="cantrips.length">
      <h3>{{ copy.cantrips }}</h3>
      <div class="tag-list"><span v-for="spell in cantrips" :key="spell">{{ spell }}</span></div>
    </template>

    <template v-if="preparedSpells.length">
      <h3>{{ copy.preparedSpells }}</h3>
      <div class="tag-list"><span v-for="spell in preparedSpells" :key="spell">{{ spell }}</span></div>
    </template>

    <template v-for="row in featSpellRows" :key="row.feat">
      <h3>{{ copy.originFeatSpells }} · {{ row.feat }}<small> · {{ copy.spellAbilityShort }} {{ row.ability }}</small></h3>
      <div class="tag-list">
        <span v-for="spell in row.cantrips" :key="spell">{{ spell }} · {{ copy.cantripTag }}</span>
        <span v-if="row.spell">{{ row.spell }} · {{ row.freeCastUsed ? copy.freeCastUsed : copy.freeCastReady }}</span>
      </div>
    </template>
  </div>
</template>

<style scoped>
.center-panel { display: grid; gap: 12px; min-height: 240px; }
.locked-note { padding: 14px 16px; border-left: 4px solid var(--df-interactive); border-radius: 8px; background: color-mix(in srgb, var(--df-interactive) 11%, transparent); margin: 0; }
.read-only-panel dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; margin: 0; }
.read-only-panel dl div { padding: 12px; border: 1px solid var(--df-border-soft); border-radius: 10px; }
.read-only-panel dt { color: var(--df-text-muted); font-size: 12px; }
.read-only-panel dd { margin: 4px 0 0; font-weight: 700; }
.resource-section { display: grid; gap: 10px; padding: 14px; border: 1px solid var(--df-border-soft); border-radius: 12px; background: color-mix(in srgb, var(--df-surface-1) 92%, var(--df-accent) 4%); }
.section-heading { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
.section-heading h3 { margin: 0; }
.section-heading span { color: var(--df-text-muted); font-size: 12px; }
.spell-slot-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 8px; }
.spell-slot-card { display: grid; gap: 6px; padding: 10px; border: 1px solid var(--df-border-soft); border-radius: 9px; background: color-mix(in srgb, var(--df-control-bg) 72%, transparent); }
.spell-slot-card small { color: var(--df-text-muted); }
.spell-slot-card strong { font-size: 20px; }
.spell-slot-card strong span { color: var(--df-text-muted); font-size: 14px; font-weight: 400; }
.slot-meter { height: 4px; overflow: hidden; border-radius: 99px; background: color-mix(in srgb, var(--df-text) 12%, transparent); }
.slot-meter i { display: block; height: 100%; border-radius: inherit; background: var(--df-accent); }
.tag-list { display: flex; flex-wrap: wrap; gap: 8px; min-width: 0; }
.tag-list span { max-width: 100%; padding: 5px 9px; border: 1px solid var(--df-border-soft); border-radius: 999px; overflow-wrap: anywhere; font-size: 12px; }
h3 { margin: 4px 0 0; font-size: 14px; }
</style>

<script setup lang="ts">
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

defineProps<{
  abilityLabel: string
  spellAttackBonus: number
  spellSaveDc: string | number
  spellSlotRows: SpellSlotRow[]
  cantrips: string[]
  preparedSpells: string[]
  featSpellRows: FeatSpellRow[]
  zh: boolean
}>()
</script>

<template>
  <div class="center-panel read-only-panel spells-panel" data-testid="character-spells-tab">
    <p class="locked-note">{{ zh ? '法术位会在战斗、休息与升级时由规则引擎更新，不需要手工计算。' : 'Spell slots are updated automatically by combat, rest, and advancement rules.' }}</p>

    <dl v-if="abilityLabel && abilityLabel !== '—'">
      <div><dt>{{ zh ? '施法关键属性' : 'Spellcasting ability' }}</dt><dd>{{ abilityLabel }}</dd></div>
      <div><dt>{{ zh ? '法术攻击' : 'Spell attack' }}</dt><dd>+{{ spellAttackBonus }}</dd></div>
      <div><dt>{{ zh ? '法术豁免 DC' : 'Spell save DC' }}</dt><dd>{{ spellSaveDc }}</dd></div>
    </dl>

    <section v-if="spellSlotRows.length" class="resource-section">
      <div class="section-heading">
        <h3>{{ zh ? '法术位' : 'Spell slots' }}</h3>
        <span>{{ zh ? '当前 / 上限' : 'Current / max' }}</span>
      </div>
      <div class="spell-slot-grid">
        <article v-for="slot in spellSlotRows" :key="slot.level" class="spell-slot-card">
          <small>{{ zh ? `${slot.level} 环` : `Level ${slot.level}` }}</small>
          <strong>{{ slot.current }} <span>/ {{ slot.maximum }}</span></strong>
          <div class="slot-meter" aria-hidden="true"><i :style="{ width: `${slot.maximum ? Math.min(100, Math.max(0, slot.current / slot.maximum * 100)) : 0}%` }"></i></div>
        </article>
      </div>
    </section>

    <template v-if="cantrips.length">
      <h3>{{ zh ? '戏法' : 'Cantrips' }}</h3>
      <div class="tag-list"><span v-for="spell in cantrips" :key="spell">{{ spell }}</span></div>
    </template>

    <template v-if="preparedSpells.length">
      <h3>{{ zh ? '已准备法术' : 'Prepared spells' }}</h3>
      <div class="tag-list"><span v-for="spell in preparedSpells" :key="spell">{{ spell }}</span></div>
    </template>

    <template v-for="row in featSpellRows" :key="row.feat">
      <h3>{{ zh ? '起源专长法术' : 'Origin feat spells' }} · {{ row.feat }}<small> · {{ zh ? '施法属性' : 'Spellcasting ability' }} {{ row.ability }}</small></h3>
      <div class="tag-list">
        <span v-for="spell in row.cantrips" :key="spell">{{ spell }} · {{ zh ? '戏法' : 'Cantrip' }}</span>
        <span v-if="row.spell">{{ row.spell }} · {{ row.freeCastUsed ? (zh ? '免费施放已用（长休恢复）' : 'Free cast used (Long Rest)') : (zh ? '可免费施放 1 次' : '1 free cast ready') }}</span>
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

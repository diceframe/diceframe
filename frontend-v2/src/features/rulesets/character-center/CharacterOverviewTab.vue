<script setup lang="ts">
import type { CharacterClassFeature } from '@/api/types'

export interface SaveRow {
  key: string
  label: string
  bonus: string
  proficient: boolean
}

export interface SkillRow {
  key: string
  label: string
  ability: string
  bonus: string
  proficient: boolean
  expertise: boolean
}

defineProps<{
  level: number
  classLabel: string
  hp: number
  maxHp: number
  armorClass: string | number
  proficiencyBonus: number
  abilities: Array<{ key: string; label: string; score: number; modifier: string }>
  saves: SaveRow[]
  skills: SkillRow[]
  equipmentItems: string[]
  classFeatures: CharacterClassFeature[]
  featureValueText: (feature: CharacterClassFeature) => string
  zh: boolean
}>()
</script>

<template>
  <div class="center-panel overview-panel">
    <div class="vital-grid">
      <article><small>{{ zh ? '等级' : 'Level' }}</small><strong>{{ level }}</strong><span>{{ classLabel }}</span></article>
      <article><small>{{ zh ? '生命值' : 'Hit Points' }}</small><strong>{{ hp }}/{{ maxHp }}</strong><span>{{ zh ? '归零会陷入濒死' : 'At zero, you begin dying' }}</span></article>
      <article><small>{{ zh ? '护甲等级' : 'Armor Class' }}</small><strong>{{ armorClass }}</strong><span>{{ zh ? '敌人通常要达到此数值才能命中' : 'Enemies usually need this result to hit' }}</span></article>
      <article><small>{{ zh ? '熟练加值' : 'Proficiency' }}</small><strong>+{{ proficiencyBonus }}</strong><span>{{ zh ? '你擅长的检定会加上它' : 'Added to things you are trained in' }}</span></article>
    </div>

    <div class="ability-grid">
      <article v-for="ab in abilities" :key="ab.key">
        <small>{{ ab.label }}</small><strong>{{ ab.score }}</strong><span>{{ ab.modifier }}</span>
      </article>
    </div>

    <section v-if="saves.length" class="overview-block" data-testid="char-saves-grid">
      <div class="section-heading">
        <h3>{{ zh ? '六维豁免' : 'Saving throws' }}</h3>
        <span>{{ zh ? '● 表示具备豁免熟练' : '● indicates proficiency' }}</span>
      </div>
      <div class="saves-grid">
        <div v-for="save in saves" :key="save.key" class="save-chip" :class="{ proficient: save.proficient }">
          <i aria-hidden="true">{{ save.proficient ? '●' : '○' }}</i>
          <span>{{ save.label }}</span>
          <b>{{ save.bonus }}</b>
        </div>
      </div>
    </section>

    <section v-if="skills.length" class="overview-block" data-testid="char-skills-list">
      <div class="section-heading">
        <h3>{{ zh ? '技能与熟练' : 'Skills & proficiencies' }}</h3>
        <span>{{ zh ? '★ 专精 · ● 熟练' : '★ Expertise · ● Proficient' }}</span>
      </div>
      <div class="skills-grid">
        <div
          v-for="skill in skills"
          :key="skill.key"
          class="skill-row"
          :class="{ proficient: skill.proficient, expertise: skill.expertise }"
        >
          <i aria-hidden="true">{{ skill.expertise ? '★' : skill.proficient ? '●' : '○' }}</i>
          <span class="skill-name">{{ skill.label }}</span>
          <small>{{ skill.ability }}</small>
          <b>{{ skill.bonus }}</b>
        </div>
      </div>
    </section>

    <section v-if="equipmentItems.length" class="overview-block" data-testid="char-equipment-list">
      <div class="section-heading">
        <h3>{{ zh ? '当前装备' : 'Equipped gear' }}</h3>
        <span>{{ equipmentItems.length }}</span>
      </div>
      <div class="tag-list">
        <span v-for="(item, i) in equipmentItems" :key="`${item}-${i}`">{{ item }}</span>
      </div>
    </section>

    <section v-if="classFeatures.length" class="class-feature-section">
      <div class="section-heading">
        <h3>{{ zh ? '职业能力' : 'Class features' }}</h3>
        <span>{{ zh ? '来自当前职业与等级' : 'From your current class and level' }}</span>
      </div>
      <article v-for="feature in classFeatures" :key="feature.id" class="class-feature-card">
        <header><strong>{{ feature.name }}</strong><small v-if="featureValueText(feature)">{{ featureValueText(feature) }}</small></header>
        <p v-if="feature.summary">{{ feature.summary }}</p>
      </article>
    </section>
  </div>
</template>

<style scoped>
.center-panel { display: grid; gap: 16px; min-height: 320px; }
.vital-grid, .ability-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; }
.vital-grid article, .ability-grid article { display: grid; gap: 4px; padding: 14px; border: 1px solid var(--df-border-soft); border-radius: 14px; background: color-mix(in srgb, var(--df-surface-1) 90%, var(--df-accent) 4%); }
.vital-grid strong { font-size: 24px; }
.ability-grid strong { font-size: 22px; }
.vital-grid small, .ability-grid small, .vital-grid span { color: var(--df-text-muted); }
.ability-grid { grid-template-columns: repeat(6, 1fr); }
.ability-grid article { text-align: center; }
.overview-block { display: grid; gap: 8px; padding: 12px 14px; border: 1px solid var(--df-border-soft); border-radius: 12px; background: color-mix(in srgb, var(--df-surface-1) 92%, var(--df-accent) 3%); }
.section-heading { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
.section-heading h3 { margin: 0; font-size: 14px; }
.section-heading span { color: var(--df-text-muted); font-size: 12px; }
.saves-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px; }
.save-chip { display: flex; align-items: center; gap: 6px; padding: 6px 10px; border: 1px solid var(--df-border-soft); border-radius: 9px; background: var(--df-surface-2); font-size: 12px; }
.save-chip i { font-style: normal; font-size: 10px; color: var(--df-text-muted); }
.save-chip.proficient { border-color: color-mix(in srgb, var(--df-accent) 48%, var(--df-border-soft)); }
.save-chip.proficient i { color: var(--df-accent-strong); }
.save-chip b { margin-left: auto; font-variant-numeric: tabular-nums; }
.skills-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 6px; }
.skill-row { display: flex; align-items: center; gap: 6px; padding: 5px 9px; border: 1px solid var(--df-border-soft); border-radius: 8px; background: color-mix(in srgb, var(--df-surface-2) 70%, transparent); font-size: 12px; }
.skill-row i { font-style: normal; font-size: 10px; color: var(--df-text-muted); }
.skill-row.proficient i, .skill-row.expertise i { color: var(--df-accent-strong); }
.skill-row.proficient, .skill-row.expertise { border-color: color-mix(in srgb, var(--df-accent) 40%, var(--df-border-soft)); }
.skill-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.skill-row small { color: var(--df-text-muted); font-size: 10px; text-transform: uppercase; }
.skill-row b { margin-left: auto; font-variant-numeric: tabular-nums; }
.tag-list { display: flex; flex-wrap: wrap; gap: 8px; min-width: 0; }
.tag-list span { max-width: 100%; padding: 5px 9px; border: 1px solid var(--df-border-soft); border-radius: 999px; overflow-wrap: anywhere; font-size: 12px; }
.class-feature-section { display: grid; gap: 10px; }
.class-feature-card { display: grid; gap: 5px; padding: 12px 14px; border: 1px solid var(--df-border-soft); border-radius: 12px; background: color-mix(in srgb, var(--df-surface-1) 90%, var(--df-accent) 4%); }
.class-feature-card header { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.class-feature-card header small { color: var(--df-accent-strong); }
.class-feature-card p { margin: 0; color: var(--df-text-muted); line-height: 1.5; }
@media (max-width: 700px) {
  .vital-grid { grid-template-columns: repeat(2, 1fr); }
  .ability-grid { grid-template-columns: repeat(3, 1fr); }
  .saves-grid { grid-template-columns: repeat(2, 1fr); }
}
</style>

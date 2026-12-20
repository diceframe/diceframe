export function characterCenterCopy(zh: boolean) {
  return {
    unnamed: zh ? '未命名冒险者' : 'Unnamed adventurer',
    init: zh ? '先攻' : 'INIT',
    speed: zh ? '速度' : 'SPD',
    passivePerception: zh ? '被动察觉' : 'PP',
    goRest: zh ? '去休整 / 恢复' : 'Rest & Recover',
    level: zh ? '等级' : 'Level',
    hp: zh ? '生命值' : 'Hit Points',
    hpHint: zh ? '归零会陷入濒死' : 'At zero, you begin dying',
    ac: zh ? '护甲等级' : 'Armor Class',
    acHint: zh ? '敌人通常要达到此数值才能命中' : 'Enemies usually need this result to hit',
    proficiency: zh ? '熟练加值' : 'Proficiency',
    proficiencyHint: zh ? '你擅长的检定会加上它' : 'Added to things you are trained in',
    savingThrows: zh ? '六维豁免' : 'Saving throws',
    savingThrowsHint: zh ? '● 表示具备豁免熟练' : '● indicates proficiency',
    skillsTitle: zh ? '技能与熟练' : 'Skills & proficiencies',
    skillsHint: zh ? '★ 专精 · ● 熟练' : '★ Expertise · ● Proficient',
    equippedGear: zh ? '当前装备' : 'Equipped gear',
    classFeatures: zh ? '职业能力' : 'Class features',
    classFeaturesHint: zh ? '来自当前职业与等级' : 'From your current class and level',
    permanentModifiers: zh ? '永久修正' : 'Permanent modifiers',
    permanentModifiersHint: zh
      ? '写在角色卡上的永久数值修正及其来源，来自研读手册或宝典'
      : 'Lasting changes to this sheet and where they came from (studied manuals and tomes)',
    permanentModifierEffect: (effect: { ability_name: string; bonus: number; maximum: number }) => (
      zh
        ? `${effect.ability_name} +${effect.bonus}（上限 ${effect.maximum}）`
        : `${effect.ability_name} +${effect.bonus} (max ${effect.maximum})`
    ),
    spellsLockedNote: zh
      ? '法术位会在战斗、休息与升级时由规则引擎更新，不需要手工计算。'
      : 'Spell slots are updated automatically by combat, rest, and advancement rules.',
    spellAbility: zh ? '施法属性' : 'Spellcasting ability',
    spellAttack: zh ? '法术攻击' : 'Spell attack',
    spellSaveDc: zh ? '法术豁免 DC' : 'Spell save DC',
    spellSlots: zh ? '法术位' : 'Spell slots',
    currentMax: zh ? '当前 / 上限' : 'Current / max',
    slotLevel: (level: string) => (zh ? `${level} 环` : `Level ${level}`),
    cantrips: zh ? '戏法' : 'Cantrips',
    preparedSpells: zh ? '已准备法术' : 'Prepared spells',
    originFeatSpells: zh ? '起源专长法术' : 'Origin feat spells',
    spellAbilityShort: zh ? '施法属性' : 'Spellcasting ability',
    cantripTag: zh ? '戏法' : 'Cantrip',
    freeCastUsed: zh ? '免费施放已用（长休恢复）' : 'Free cast used (Long Rest)',
    freeCastReady: zh ? '可免费施放 1 次' : '1 free cast ready',
  }
}

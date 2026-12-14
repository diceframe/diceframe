<script setup lang="ts">
/**
 * 物品的法术子选择。
 *
 * 一根法杖能放十几条法术，一个 `select` 里要同时显示"名称 + 充能价"，所以拆成
 * 独立文件：战斗面板已经压在体积棘轮上（1870 / 上限 1870，余量 0），而这十行
 * 与本面板其余状态无关——它只读服务端投影的 `spells`、写一个选择键。
 *
 * 选择键是 `spell@level`，不是法术 id：治愈法杖的疗伤术按环卖四个价，同一个
 * 法术在清单里出现四次；只用 id 当值时四行共用一个选中项。
 *
 * 只列**现在能点**的条目：没有机制、需要物品放不了的原点、充能不够的，服务端
 * 已经过滤并计数进 `spells_pending`。界面不重复判规则，否则两处判定迟早分叉。
 */

import { itemSpellKey, type ItemSpellRow } from './combatSupport'

defineProps<{ label: string; unit: string; levelUnit?: string; spells?: ItemSpellRow[] }>()
const spell = defineModel<string>('spell', { required: true })
</script>

<template>
  <label>{{ label }}
    <select v-model="spell">
      <option v-for="row in spells || []" :key="itemSpellKey(row)" :value="itemSpellKey(row)">
        {{ row.name || row.spell }}{{ row.slot_level ? ` · ${row.slot_level} ${levelUnit}` : '' }}{{ row.charge_cost ? ` · ${row.charge_cost} ${unit}` : '' }}
      </option>
    </select>
  </label>
</template>

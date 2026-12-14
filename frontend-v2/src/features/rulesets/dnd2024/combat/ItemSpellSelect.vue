<script setup lang="ts">
/**
 * 物品的法术子选择。
 *
 * 一根法杖能放十几条法术，一个 `select` 里要同时显示"名称 + 充能价"，所以拆成
 * 独立文件：战斗面板已经压在体积棘轮上（1870 / 上限 1870，余量 0），而这十行
 * 与本面板其余状态无关——它只读服务端投影的 `spells`、写一个法术 id。
 *
 * 只列**现在能点**的条目：没有机制、需要物品放不了的原点、充能不够的，服务端
 * 已经过滤并计数进 `spells_pending`。界面不重复判规则，否则两处判定迟早分叉。
 */

type ItemSpell = {
  spell: string
  name?: string
  charge_cost: number
  slot_level?: number
}

defineProps<{ label: string; unit: string; spells?: ItemSpell[] }>()
const spell = defineModel<string>('spell', { required: true })
</script>

<template>
  <label>{{ label }}
    <select v-model="spell">
      <option v-for="row in spells || []" :key="row.spell" :value="row.spell">
        {{ row.name || row.spell }}{{ row.charge_cost ? ` · ${row.charge_cost} ${unit}` : '' }}
      </option>
    </select>
  </label>
</template>

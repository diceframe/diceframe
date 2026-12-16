<script setup lang="ts">
/**
 * 物品的落点选择。
 *
 * 战斗侧与探索侧各有一处一模一样的下拉。拆成独立文件有两个理由：战斗面板
 * 已经压在体积棘轮上（1886 行，100 行余量只剩 6），而这十行与本面板的其余
 * 状态无关——它只读一份目标列表、写一个 id。
 *
 * 目标列表由服务端投影给出（`available_intents` 的 `targets`），本组件不
 * 自行过滤：谁可以被治疗由引擎判断，界面只负责让人选。
 */

import type { RulesetCombatTarget } from '@/api/types'

defineProps<{ label: string; targets?: RulesetCombatTarget[] }>()
const target = defineModel<string>('target', { required: true })
</script>

<template>
  <label>{{ label }}
    <select v-model="target">
      <option v-for="item in targets || []" :key="item.actor_id" :value="item.actor_id">
        {{ item.name }} · {{ item.hp }}/{{ item.max_hp }} HP
      </option>
    </select>
  </label>
</template>

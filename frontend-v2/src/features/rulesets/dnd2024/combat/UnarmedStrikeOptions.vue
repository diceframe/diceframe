<script setup lang="ts">
/**
 * 徒手打击的三个选项。
 *
 * 三者共用一次攻击检定，所以是一组单选而不是三个按钮：并排按钮会让人
 * 以为能连打三次。推撞的子选项只在选中"推撞"后才出现，平时不占版面。
 *
 * 拆成独立文件是因为战斗面板已经压在体积棘轮上（1872 行），而这三十行
 * 模板与面板的其他状态无关——它只读两个值、写两个值。
 */

const OPTIONS = ['damage', 'grapple', 'shove'] as const
const SHOVE_EFFECTS = ['push', 'prone'] as const

type UnarmedCopy = {
  unarmedOption: string
  unarmedDamage: string
  unarmedGrapple: string
  unarmedShove: string
  unarmedPush: string
  unarmedProne: string
}
defineProps<{ copy: UnarmedCopy }>()
const option = defineModel<(typeof OPTIONS)[number]>('option', { required: true })
const shoveEffect = defineModel<(typeof SHOVE_EFFECTS)[number]>('shove', { required: true })
</script>

<template>
  <div class="unarmed-options" data-testid="unarmed-options">
    <p class="unarmed-head">{{ copy.unarmedOption }}</p>
    <label v-for="choice in OPTIONS" :key="choice">
      <input v-model="option" type="radio" :value="choice" />
      <span>
        {{ choice === 'damage' ? copy.unarmedDamage : choice === 'grapple' ? copy.unarmedGrapple : copy.unarmedShove }}
      </span>
    </label>
    <template v-if="option === 'shove'">
      <label v-for="effect in SHOVE_EFFECTS" :key="effect" class="shove-effect">
        <input v-model="shoveEffect" type="radio" :value="effect" />
        <span>{{ effect === 'push' ? copy.unarmedPush : copy.unarmedProne }}</span>
      </label>
    </template>
  </div>
</template>

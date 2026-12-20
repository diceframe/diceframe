<script setup lang="ts">
import { computed } from 'vue'
import type { PercentileDice } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { validPercentileDice } from './presentation'

const props = defineProps<{ dice: PercentileDice }>()
const { t } = useAppLocale()
const valid = computed(() => validPercentileDice(props.dice))
</script>

<template>
  <div v-if="valid" class="space-y-1.5 py-1 text-xs" data-testid="coc-dice-faces">
    <p class="text-[var(--text-secondary)]">
      {{ t('diceUnitsDie') }}: <strong class="font-mono text-[var(--text-primary)]">{{ dice.units }}</strong>
      · {{ t('diceBonusDie') }}: {{ dice.bonus_dice }}
      · {{ t('dicePenaltyDie') }}: {{ dice.penalty_dice }}
    </p>
    <div class="flex flex-wrap gap-1.5" :aria-label="t('diceTensDie')">
      <span
        v-for="(ten, index) in dice.tens"
        :key="index"
        class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border font-mono text-[11.5px]"
        :class="index === dice.taken_index
          ? 'border-[var(--success)] bg-[var(--success-soft)] text-[var(--success)] font-bold'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]'"
        :data-testid="index === dice.taken_index ? 'coc-dice-taken' : undefined"
      >
        <span>{{ String(ten).padStart(2, '0') }} + {{ dice.units }} = {{ dice.candidates[index] }}</span>
        <small v-if="index === dice.taken_index" class="font-sans font-semibold">{{ t('checkDiceTaken') }}</small>
      </span>
    </div>
  </div>
</template>

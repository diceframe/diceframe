<script setup lang="ts">
import { Dices } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { PendingPlayerRoll } from '@/api/types'
import { useAndroidShakeRoll } from '@/composables/useAndroidShakeRoll'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ pending: PendingPlayerRoll; busy?: boolean; dock?: boolean }>()
const emit = defineEmits<{ roll: [token: string] }>()
const { t } = useAppLocale()

function roll() {
  if (props.busy) return
  if (props.dock) document.getElementById('current-player-roll')?.scrollIntoView({ block: 'nearest' })
  emit('roll', props.pending.token)
}

useAndroidShakeRoll({
  canRoll: () => Boolean(props.dock && !props.busy && props.pending?.token),
  rollKey: () => String(props.pending?.token || ''),
  onCommit: () => {
    roll()
  },
})
</script>

<template>
  <div
    v-if="dock"
    class="shrink-0 border-t border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"
  >
    <div class="mx-auto flex max-w-[820px] flex-wrap items-center justify-between gap-3">
      <div class="min-w-0 flex-1 space-y-1.5">
        <p class="flex items-center gap-2 font-semibold text-[var(--accent-strong)]" role="status">
          <Dices class="h-5 w-5 shrink-0" aria-hidden="true" />
          {{ busy ? t('diceRolling') : pending.checks.length === 1 ? t('playerRollCountOne') : t('playerRollCount', { count: pending.checks.length }) }}
        </p>
        <div class="flex flex-wrap gap-1.5 text-xs text-[var(--text-secondary)]">
          <span
            v-for="check in pending.checks"
            :key="check.id"
            class="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 py-0.5"
          >
            <span>{{ check.actor_name }} · {{ check.label || t('checkLabel') }}</span>
            <span v-if="check.dice" class="font-mono text-[var(--text-muted)]">{{ check.dice }}</span>
          </span>
        </div>
      </div>
      <DfButton variant="primary" :disabled="busy" @click="roll">
        {{ pending.checks.length > 1 ? t('playerRollAll') : t('playerRollButton') }}
      </DfButton>
    </div>
  </div>
  <div
    v-else
    id="current-player-roll"
    class="mx-auto w-full max-w-[820px] flex flex-wrap items-center gap-2 rounded-xl border border-[var(--accent-border)]/70 bg-[var(--bg-surface-2)]/80 px-3.5 py-2.5 text-xs"
    role="status"
  >
    <span class="inline-flex items-center gap-1.5 font-semibold text-[var(--accent-strong)] shrink-0">
      <Dices class="h-4 w-4 shrink-0" aria-hidden="true" />
      {{ busy ? t('diceRolling') : t('playerRollWaiting') }}
    </span>
    <span
      v-for="check in pending.checks"
      :key="check.id"
      class="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 py-0.5 text-[var(--text-primary)]"
    >
      <span>{{ check.actor_name }} · {{ check.label || t('checkLabel') }}</span>
      <span v-if="check.dice" class="font-mono text-[var(--text-muted)]">{{ check.dice }}</span>
    </span>
  </div>
</template>

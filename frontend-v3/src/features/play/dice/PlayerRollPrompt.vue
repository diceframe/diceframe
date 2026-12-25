<script setup lang="ts">
import { Dices } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { PendingPlayerRoll } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ pending: PendingPlayerRoll; busy?: boolean; dock?: boolean }>()
const emit = defineEmits<{ roll: [token: string] }>()
const { t } = useAppLocale()

function roll() {
  if (props.busy) return
  if (props.dock) document.getElementById('current-player-roll')?.scrollIntoView({ block: 'nearest' })
  emit('roll', props.pending.token)
}
</script>

<template>
  <div
    :id="dock ? undefined : 'current-player-roll'"
    :class="dock
    ? 'shrink-0 border-t border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]'
    : 'mx-auto w-full max-w-[820px] rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)] p-4'"
  >
    <div class="mx-auto flex max-w-[820px] flex-wrap items-center justify-between gap-3">
      <div class="min-w-0 flex-1">
        <p class="flex items-center gap-2 font-semibold text-[var(--accent-strong)]" role="status">
          <Dices class="h-5 w-5 shrink-0" aria-hidden="true" />
          {{ busy ? t('diceRolling') : dock ? t('playerRollCount', { count: pending.checks.length }) : t('playerRollWaiting') }}
        </p>
        <ul v-if="!dock" class="mt-2 space-y-1 text-sm text-[var(--text-primary)]">
          <li v-for="check in pending.checks" :key="check.id">
            {{ check.actor_name }} · {{ check.label || t('checkLabel') }}
            <span v-if="check.dice" class="ml-1 font-mono text-[var(--text-muted)]">{{ check.dice }}</span>
          </li>
        </ul>
      </div>
      <DfButton variant="primary" :disabled="busy" @click="roll">
        {{ pending.checks.length > 1 ? t('playerRollAll') : t('playerRollButton') }}
      </DfButton>
    </div>
  </div>
</template>

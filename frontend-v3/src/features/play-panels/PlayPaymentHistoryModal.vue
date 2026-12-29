<script setup lang="ts">
import DfModal from '@/components/ui/DfModal.vue'
import type { GameDetail, PlayerSeat } from '@/api/types'
import type { CurrencySystem } from '@/lib/currency'
import { useAppLocale } from '@/lib/i18n'
import PlayPaymentHistory from './PlayPaymentHistory.vue'

withDefaults(defineProps<{
  open: boolean
  game: GameDetail | null
  players: PlayerSeat[]
  isGm?: boolean
  activeUserId?: string
  currencySystem?: CurrencySystem | null
  currencyFallbackLabel?: string
}>(), { isGm: false })

const emit = defineEmits<{
  'update:open': [value: boolean]
}>()

const { t } = useAppLocale()
</script>

<template>
  <DfModal
    :open="open"
    :title="t('paymentHistoryTitle')"
    :subtitle="isGm ? t('paymentHistorySubtitleGm') : t('paymentHistorySubtitleOwn')"
    size="lg"
    @update:open="emit('update:open', $event)"
  >
    <PlayPaymentHistory
      :game="game"
      :players="players"
      :is-gm="isGm"
      :active-user-id="activeUserId"
      :currency-system="currencySystem"
      :currency-fallback-label="currencyFallbackLabel"
    />
  </DfModal>
</template>

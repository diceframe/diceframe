<script setup lang="ts">
import { computed } from 'vue'
import DfModal from '@/components/ui/DfModal.vue'
import type { PlayerSeat } from '@/api/types'
import type { CurrencySystem } from '@/lib/currency'
import { useAppLocale } from '@/lib/i18n'
import PlayPaymentProposalForm from './PlayPaymentProposalForm.vue'

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  players: PlayerSeat[]
  activeUserId?: string
  currencySystem?: CurrencySystem | null
  currencyFallbackLabel?: string
  selfCheckout?: boolean
  initialPayerUid?: string
  initialRecipientUid?: string
  initialItems?: string[]
  initialReason?: string
}>(), {
  activeUserId: '',
  currencySystem: null,
  currencyFallbackLabel: '',
  selfCheckout: false,
  initialPayerUid: '',
  initialRecipientUid: '',
  initialItems: () => [],
  initialReason: '',
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  refresh: []
}>()

const { t } = useAppLocale()

const modalTitle = computed(() =>
  props.selfCheckout ? t('paymentSelfCheckoutTitle') : t('paymentCreateTitle'),
)

function onSubmitted() {
  emit('update:open', false)
  emit('refresh')
}
</script>

<template>
  <DfModal
    :open="open"
    :title="modalTitle"
    size="md"
    @update:open="emit('update:open', $event)"
  >
    <PlayPaymentProposalForm
      v-if="open"
      :game-key="gameKey"
      :players="players"
      :active-user-id="activeUserId"
      :currency-system="currencySystem"
      :currency-fallback-label="currencyFallbackLabel"
      :self-checkout="selfCheckout"
      :initial-payer-uid="initialPayerUid"
      :initial-recipient-uid="initialRecipientUid"
      :initial-items="initialItems"
      :initial-reason="initialReason"
      show-cancel
      @submitted="onSubmitted"
      @cancel="emit('update:open', false)"
    />
  </DfModal>
</template>

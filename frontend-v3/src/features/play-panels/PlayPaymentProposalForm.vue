<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { errorMessage } from '@/api/client'
import type { PlayerSeat } from '@/api/types'
import { playDeepApi } from '@/features/rulesets/api'
import {
  currencyEditableUnitLabel,
  currencyInputStep,
  parseCurrencyInput,
  type CurrencySystem,
} from '@/lib/currency'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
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
  showCancel?: boolean
}>(), {
  activeUserId: '',
  currencySystem: null,
  currencyFallbackLabel: '',
  selfCheckout: false,
  initialPayerUid: '',
  initialRecipientUid: '',
  initialItems: () => [],
  initialReason: '',
  showCancel: false,
})

const emit = defineEmits<{
  submitted: []
  cancel: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const payerUid = ref('')
const recipientUid = ref('')
const amountInput = ref('')
const reason = ref('')
const itemsText = ref('')
const busy = ref(false)
const formError = ref('')

const playerOptions = computed(() =>
  props.players.map(p => ({
    value: p.user_id,
    label: String(p.character_name || p.name || p.user_id),
  })),
)

const editableUnitLabel = computed(() =>
  currencyEditableUnitLabel(props.currencySystem, props.currencyFallbackLabel),
)

const amountLabel = computed(() =>
  editableUnitLabel.value
    ? `${t('paymentAmount')} (${editableUnitLabel.value})`
    : t('paymentAmount'),
)

const inputStep = computed(() => currencyInputStep(props.currencySystem))

const parsedItems = computed(() =>
  itemsText.value
    .split(/[,，、\n]+/u)
    .map(item => item.trim())
    .filter(Boolean)
    .slice(0, 8),
)

function syncDefaults() {
  const selfUid = props.activeUserId || props.initialPayerUid || props.players[0]?.user_id || ''
  if (props.selfCheckout) {
    payerUid.value = selfUid
    recipientUid.value = selfUid
  } else {
    payerUid.value = props.initialPayerUid || props.activeUserId || props.players[0]?.user_id || ''
    recipientUid.value = props.initialRecipientUid || payerUid.value
  }
  itemsText.value = (props.initialItems || []).filter(Boolean).slice(0, 8).join(', ')
  reason.value = props.initialReason || ''
  amountInput.value = ''
  formError.value = ''
}

watch(
  () => [
    props.selfCheckout,
    props.initialPayerUid,
    props.initialRecipientUid,
    props.initialReason,
    (props.initialItems || []).join('|'),
    props.activeUserId,
    props.players.length,
  ],
  () => { syncDefaults() },
  { immediate: true },
)

async function handleSubmit() {
  if (busy.value || !props.gameKey) return
  formError.value = ''
  const effectivePayer = props.selfCheckout ? (props.activeUserId || payerUid.value) : payerUid.value
  const effectiveRecipient = props.selfCheckout ? effectivePayer : (recipientUid.value || effectivePayer)
  if (!effectivePayer) {
    formError.value = t('paymentPayerRequired')
    return
  }
  const canonicalAmount = parseCurrencyInput(amountInput.value, props.currencySystem)
  if (canonicalAmount === null) {
    formError.value = t('paymentAmountInvalid')
    return
  }
  const trimmedReason = reason.value.trim()
  if (!trimmedReason && !parsedItems.value.length) {
    formError.value = t('paymentReasonOrItemsRequired')
    return
  }
  busy.value = true
  try {
    await playDeepApi.createPayment(props.gameKey, {
      payer_uid: effectivePayer,
      recipient_uid: effectiveRecipient,
      source: props.selfCheckout ? 'player_self' : 'gm_manual',
      amount: canonicalAmount,
      reason: trimmedReason,
      items: parsedItems.value,
    })
    toast.success(t('paymentProposalCreated'))
    amountInput.value = ''
    reason.value = ''
    itemsText.value = ''
    emit('submitted')
  } catch (err) {
    formError.value = errorMessage(err)
    toast.error(formError.value)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <form class="space-y-3" data-testid="payment-proposal-form" @submit.prevent="handleSubmit">
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
      <DfField :label="t('paymentPayer')" required>
        <template #default="{ id }">
          <DfSelect
            :id="id"
            v-model="payerUid"
            :options="playerOptions"
            :disabled="selfCheckout || busy"
            :aria-label="t('paymentPayer')"
            data-testid="payment-payer-select"
          />
        </template>
      </DfField>

      <DfField :label="t('paymentRecipient')">
        <template #default="{ id }">
          <DfSelect
            :id="id"
            v-model="recipientUid"
            :options="playerOptions"
            :disabled="selfCheckout || busy"
            :aria-label="t('paymentRecipient')"
            data-testid="payment-recipient-select"
          />
        </template>
      </DfField>
    </div>

    <DfField
      :label="amountLabel"
      :hint="editableUnitLabel ? t('paymentEditableUnitHint', { unit: editableUnitLabel }) : ''"
      required
    >
      <template #default="{ id }">
        <DfInput
          :id="id"
          v-model="amountInput"
          type="number"
          inputmode="decimal"
          :step="inputStep"
          min="0"
          :disabled="busy"
          :placeholder="t('paymentAmountPlaceholder')"
          data-testid="payment-amount-input"
        />
      </template>
    </DfField>

    <DfField :label="t('paymentReason')" :hint="t('paymentReasonOptionalWithItems')">
      <template #default="{ id }">
        <DfInput
          :id="id"
          v-model="reason"
          type="text"
          :disabled="busy"
          :placeholder="t('paymentReasonPlaceholder')"
          data-testid="payment-reason-input"
        />
      </template>
    </DfField>

    <DfField :label="t('paymentItems')" :hint="t('paymentItemsMaxHint')">
      <template #default="{ id }">
        <DfTextarea
          :id="id"
          v-model="itemsText"
          rows="2"
          :disabled="busy"
          :placeholder="t('paymentItemsPlaceholder')"
          data-testid="payment-items-input"
        />
      </template>
    </DfField>

    <DfAlert v-if="formError" variant="danger">{{ formError }}</DfAlert>
    <DfAlert variant="info">{{ t('paymentProposalHelp') }}</DfAlert>

    <div class="flex items-center justify-end gap-2 pt-1">
      <DfButton v-if="showCancel" type="button" size="sm" variant="ghost" :disabled="busy" @click="emit('cancel')">
        {{ t('cancel') }}
      </DfButton>
      <DfButton type="submit" size="sm" variant="primary" :loading="busy" data-testid="payment-submit-btn">
        {{ t('paymentSubmit') }}
      </DfButton>
    </div>
  </form>
</template>

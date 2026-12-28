<script setup lang="ts">
import { Copy, Link2, Shield, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { useAppLocale } from '@/lib/i18n'
import type { PeerConnectionState } from '@/peer/protocol/signaling'
import type { ActiveManualSeat } from '@/peer/store/peerSession'
import type { StunPresetId } from '@/peer/inviteCode'

interface SelectOption {
  value: string
  label: string
}

defineProps<{
  manualTargetOptions: SelectOption[]
  manualBusy: boolean
  manualOfferCode: string
  manualConnecting: boolean
  activeManualSeats: ActiveManualSeat[]
  peerStates: Record<string, PeerConnectionState>
  stunOptions: SelectOption[]
  seatStateLabel: (peerId: string) => string
}>()

const manualOpen = defineModel<boolean>('manualOpen', { default: false })
const manualUseIce = defineModel<boolean>('manualUseIce', { required: true })
const selectedManualTarget = defineModel<string>('selectedManualTarget', { required: true })
const manualAnswerInput = defineModel<string>('manualAnswerInput', { required: true })
const stunPreset = defineModel<StunPresetId>('stunPreset', { required: true })
const customStun = defineModel<string>('customStun', { required: true })
const customRelays = defineModel<string>('customRelays', { required: true })
const turnUrl = defineModel<string>('turnUrl', { required: true })
const turnUsername = defineModel<string>('turnUsername', { required: true })
const turnCredential = defineModel<string>('turnCredential', { required: true })
const experimentalScale = defineModel<boolean>('experimentalScale', { required: true })

const emit = defineEmits<{
  'generate-manual-offer': []
  'apply-manual-answer': []
  'copy-manual-offer': [code?: string]
  'revoke-peer': [peerId: string]
}>()

const { t } = useAppLocale()
</script>

<template>
  <div class="space-y-2.5">
    <!-- Panel 1: Step-by-step Manual Pairing Fallback (collapsed by default) -->
    <details
      :open="manualOpen"
      data-testid="direct-connect-manual-section"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3 text-xs"
      @toggle="manualOpen = ($event.target as HTMLDetailsElement).open"
    >
      <summary class="cursor-pointer font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center gap-2 select-none">
        <Link2 class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
        <span>{{ t('directConnectManualSummary') }}</span>
      </summary>

      <div class="mt-3 pt-3 border-t border-[var(--border-subtle)] space-y-3">
        <p class="text-[11px] text-[var(--text-muted)] leading-relaxed">{{ t('directConnectManualDesc') }}</p>
        <label class="flex items-center justify-between gap-2">
          <span>{{ t('directConnectManualUseIce') }}</span>
          <DfSwitch v-model="manualUseIce" data-testid="direct-connect-manual-use-ice" />
        </label>

        <!-- Step 1: Pick seat & create offer -->
        <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-2.5 space-y-2">
          <div class="flex flex-col sm:flex-row sm:items-center gap-2">
            <span class="h-4 w-4 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] text-[10px] font-bold inline-flex items-center justify-center shrink-0">1</span>
            <span class="font-medium text-[var(--text-primary)]">{{ t('directConnectManualStep1') }}</span>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <DfSelect
              v-if="manualTargetOptions.length > 1"
              v-model="selectedManualTarget"
              data-testid="direct-connect-manual-seat"
              size="sm"
              class="flex-1 min-w-[160px]"
              :options="manualTargetOptions"
            />
            <DfButton
              size="xs"
              variant="outline"
              :loading="manualBusy"
              data-testid="direct-connect-manual-offer-btn"
              @click="emit('generate-manual-offer')"
            >
              {{ t('directConnectManualGenerateBtn') }}
            </DfButton>
          </div>
          <div v-if="manualOfferCode" class="flex flex-col sm:flex-row sm:items-center gap-2 pt-0.5">
            <DfInput
              :model-value="manualOfferCode"
              data-testid="direct-connect-manual-offer-code"
              readonly
              size="sm"
              class="font-mono text-[11px] text-[var(--text-muted)]"
            />
            <DfButton size="xs" variant="primary" class="shrink-0" @click="emit('copy-manual-offer')">
              <Copy class="h-3 w-3" /><span>{{ t('directConnectCopyForFriend') }}</span>
            </DfButton>
          </div>
        </div>

        <!-- Step 2: Paste friend's answer -->
        <div v-if="manualOfferCode || activeManualSeats.length" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-2.5 space-y-2">
          <div class="flex flex-col sm:flex-row sm:items-center gap-2">
            <span class="h-4 w-4 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] text-[10px] font-bold inline-flex items-center justify-center shrink-0">2</span>
            <span class="font-medium text-[var(--text-primary)]">{{ t('directConnectManualStep2') }}</span>
          </div>
          <div class="flex flex-col sm:flex-row sm:items-center gap-2">
            <DfInput
              v-model="manualAnswerInput"
              data-testid="direct-connect-manual-answer-input"
              size="sm"
              :placeholder="t('directConnectManualAnswerPlaceholder')"
              class="font-mono text-[11px]"
            />
            <DfButton
              size="xs"
              variant="primary"
              class="shrink-0"
              data-testid="direct-connect-manual-connect-btn"
              :loading="manualConnecting"
              :disabled="!manualAnswerInput.trim()"
              @click="emit('apply-manual-answer')"
            >
              {{ t('directConnectManualConnectBtn') }}
            </DfButton>
          </div>
        </div>

        <!-- Active Manual Seats -->
        <div v-if="activeManualSeats.length" class="space-y-1.5">
          <div
            v-for="seat in activeManualSeats"
            :key="seat.peerId"
            data-testid="direct-connect-manual-seat-row"
            class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-2"
          >
            <div class="flex items-center gap-2 min-w-0">
              <span class="font-medium text-[var(--text-primary)] truncate">{{ seat.actorName || seat.peerId }}</span>
              <span
                class="rounded-full px-2 py-0.5 text-[10px]"
                :class="peerStates[seat.peerId] === 'connected'
                  ? 'bg-[var(--success-soft)] text-[var(--success)] font-medium'
                  : 'bg-[var(--bg-surface-3)] text-[var(--text-muted)]'"
              >
                {{ seatStateLabel(seat.peerId) }}
              </span>
            </div>
            <div class="flex items-center gap-1 shrink-0">
              <DfButton size="xs" variant="ghost" :aria-label="t('copy')" @click="emit('copy-manual-offer', seat.offerCode)">
                <Copy class="h-3 w-3" />
              </DfButton>
              <DfButton
                size="xs"
                variant="ghost"
                data-testid="direct-connect-manual-revoke-btn"
                :aria-label="t('directConnectRevokeSeat')"
                @click="emit('revoke-peer', seat.peerId)"
              >
                <Trash2 class="h-3 w-3 text-[var(--danger)]" />
              </DfButton>
            </div>
          </div>
        </div>
      </div>
    </details>

    <!-- Panel 2: Advanced Network Overrides (STUN / Custom Relays / TURN / Scale) -->
    <details
      data-testid="direct-connect-advanced"
      class="rounded-xl border border-[var(--border-subtle)]/80 bg-[var(--bg-surface-2)]/35 p-3 text-xs"
    >
      <summary class="cursor-pointer font-medium text-[var(--text-muted)] hover:text-[var(--text-secondary)] flex items-center gap-2 select-none">
        <Shield class="h-3.5 w-3.5 shrink-0" />
        <span>{{ t('directConnectAdvancedSummary') }}</span>
      </summary>

      <div class="mt-3 pt-3 border-t border-[var(--border-subtle)] space-y-2.5">
        <label class="block space-y-1">
          <span class="text-[11px] text-[var(--text-muted)]">{{ t('directConnectStunLabel') }}</span>
          <DfSelect v-model="stunPreset" size="sm" :options="stunOptions" />
        </label>
        <DfInput
          v-if="stunPreset === 'custom'"
          v-model="customStun"
          size="sm"
          :placeholder="t('directConnectCustomStunPlaceholder')"
        />
        <DfInput
          v-model="customRelays"
          data-testid="direct-connect-custom-relays"
          size="sm"
          :placeholder="t('directConnectCustomRelaysPlaceholder')"
        />
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <DfInput v-model="turnUrl" size="sm" :placeholder="t('directConnectTurnUrlPlaceholder')" />
          <DfInput v-model="turnUsername" size="sm" :placeholder="t('directConnectTurnUserPlaceholder')" />
          <DfInput v-model="turnCredential" size="sm" type="password" :placeholder="t('directConnectTurnPassPlaceholder')" />
        </div>
        <div class="flex items-center justify-between gap-2 pt-1">
          <div class="space-y-0.5">
            <p class="font-medium text-[var(--text-primary)]">{{ t('directConnectExperimentalScaleTitle') }}</p>
            <p class="text-[11px] text-[var(--text-muted)]">{{ t('directConnectExperimentalScaleDesc') }}</p>
          </div>
          <DfSwitch v-model="experimentalScale" data-testid="direct-connect-scale-switch" />
        </div>
      </div>
    </details>
  </div>
</template>

<script setup lang="ts">
import { Check, Copy, QrCode, RefreshCw, Trash2, Unplug, Users } from 'lucide-vue-next'
import DfQrCode from '@/components/common/DfQrCode.vue'
import RelayStatusDetails from '@/components/common/RelayStatusDetails.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { EncodedHublessInvite } from '@/peer/hubless/inviteFormats'
import type { HublessDiagnosticEvent, RelaySocketStatus } from '@/peer/hubless/trysteroAdapter'
import type { PeerConnectionState } from '@/peer/protocol/signaling'

defineProps<{
  invites: EncodedHublessInvite[]
  connectedCount: number
  creating: boolean
  isCustomRelayMode: boolean
  activeRelays: string[]
  relayStatuses: RelaySocketStatus[]
  diagnostic: HublessDiagnosticEvent | null
  relaySelectionMode: 'auto' | 'custom' | 'default'
  peerStates: Record<string, PeerConnectionState>
  copiedPeerId: string
  expandedQrPeerId: string
  seatStateLabel: (peerId: string) => string
}>()

const emit = defineEmits<{
  'rotate-relays': []
  'end-room': []
  'copy-invite': [invite: EncodedHublessInvite]
  'toggle-qr': [peerId: string]
  'revoke-peer': [peerId: string]
}>()

const { t } = useAppLocale()
</script>

<template>
  <div class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 px-3.5 py-3 flex flex-wrap items-center justify-between gap-2 text-xs">
    <div class="flex items-center gap-2">
      <span class="h-2 w-2 rounded-full bg-[var(--success)]" />
      <span class="font-semibold text-[var(--text-primary)]">
        {{ t('directConnectActiveSummary', { connected: connectedCount, total: invites.length }) }}
      </span>
    </div>
    <div class="flex items-center gap-1.5">
      <DfButton
        size="xs"
        variant="outline"
        :loading="creating"
        data-testid="direct-connect-rotate-relays"
        @click="emit('rotate-relays')"
      >
        <RefreshCw class="h-3 w-3" /><span>{{ isCustomRelayMode ? t('directConnectRegenerate') : t('directConnectRotateRelays') }}</span>
      </DfButton>
      <DfButton size="xs" variant="danger" data-testid="direct-connect-end-room" @click="emit('end-room')">
        <Unplug class="h-3 w-3" /><span>{{ t('directConnectEndRoom') }}</span>
      </DfButton>
    </div>
  </div>

  <RelayStatusDetails
    v-if="relayStatuses.length || activeRelays.length || diagnostic"
    :relay-statuses="relayStatuses"
    :fallback-relays="activeRelays"
    :selection-mode="relaySelectionMode"
    :diagnostic="diagnostic"
  />

  <p class="text-[11px] text-[var(--text-muted)]">{{ t('directConnectCloseModalKeepsAlive') }}</p>

  <div class="space-y-2 max-h-[300px] overflow-y-auto pr-1">
    <div
      v-for="inv in invites"
      :key="inv.peerId"
      data-testid="direct-connect-invite-card"
      :data-actor-id="inv.actorId || ''"
      :data-peer-id="inv.peerId"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3.5 py-2.5 space-y-2"
    >
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div class="min-w-0 space-y-0.5">
          <div class="flex items-center gap-2 text-xs">
            <Users class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
            <span class="font-semibold text-[var(--text-primary)] truncate">{{ inv.actorName || t('peerNewPlayerNumber', { number: 1 }) }}</span>
            <span
              class="rounded-full px-2 py-0.5 text-[10px] font-medium shrink-0"
              :class="peerStates[inv.peerId] === 'connected'
                ? 'bg-[var(--success-soft)] text-[var(--success)]'
                : 'bg-[var(--bg-surface-3)] text-[var(--text-muted)]'"
            >
              {{ seatStateLabel(inv.peerId) }}
            </span>
          </div>
          <p class="text-[11px] text-[var(--text-muted)] pl-5">
            {{ inv.actorId ? t('directConnectSeatExistingHint') : t('directConnectSeatOpenHint') }}
          </p>
        </div>
        <div class="flex items-center gap-1.5 shrink-0">
          <DfButton size="xs" variant="primary" @click="emit('copy-invite', inv)">
            <Check v-if="copiedPeerId === inv.peerId" class="h-3 w-3" />
            <Copy v-else class="h-3 w-3" />
            <span>{{ copiedPeerId === inv.peerId ? t('copied') : t('directConnectCopyPass') }}</span>
          </DfButton>
          <DfButton
            size="xs"
            variant="outline"
            :aria-label="t('directConnectShowQr')"
            @click="emit('toggle-qr', inv.peerId)"
          >
            <QrCode class="h-3 w-3" />
          </DfButton>
          <DfButton
            size="xs"
            variant="ghost"
            data-testid="direct-connect-revoke-btn"
            :aria-label="t('directConnectRevokeSeat')"
            @click="emit('revoke-peer', inv.peerId)"
          >
            <Trash2 class="h-3 w-3 text-[var(--danger)]" />
          </DfButton>
        </div>
      </div>
      <span data-testid="direct-connect-invite-code" class="sr-only">{{ inv.inviteCode }}</span>
      <div v-if="expandedQrPeerId === inv.peerId" class="flex justify-center pt-1.5 pb-1">
        <DfQrCode :value="inv.inviteCode" :size="148" />
      </div>
    </div>
  </div>
</template>

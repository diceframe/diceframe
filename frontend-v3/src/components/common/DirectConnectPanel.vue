<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Check, Copy, PlugZap, QrCode, RefreshCw, Shield, Trash2, Unplug, Users } from 'lucide-vue-next'
import DfQrCode from '@/components/common/DfQrCode.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { api, errorMessage } from '@/api/client'
import { gamesApi } from '@/api/endpoints'
import type { PlayerSeat } from '@/api/types'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import {
  decodeManualAnswer,
  normalizeRelayUrls,
  type EncodedHublessInvite,
} from '@/peer/hubless/inviteFormats'
import {
  STUN_PRESETS,
  stunUrlsForPreset,
  type PeerInviteTarget,
  type StunPresetId,
} from '@/peer/inviteCode'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  gameKey: string
  gameTitle?: string
  soloMode?: boolean
  seatUid?: string
}>(), {
  gameTitle: '',
  soloMode: false,
  seatUid: '',
})

const emit = defineEmits<{
  'mode-changed': [solo: boolean]
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const peerSession = usePeerSessionStore()

const players = ref<PlayerSeat[]>([])
const maxPlayers = ref(6)
const loadingSeats = ref(false)
const creating = ref(false)
const privacyAccepted = ref(false)

// Advanced network settings (collapsed by default per HANDOFF §6)
const stunPreset = ref<StunPresetId>('cloudflare')
const customStun = ref('')
const customRelays = ref('')
const turnUrl = ref('')
const turnUsername = ref('')
const turnCredential = ref('')
const experimentalScale = ref(false)

// Manual zero-third-party pairing state (T02)
const manualBusy = ref(false)
const manualOfferCode = ref('')
const manualAnswerInput = ref('')
const manualConnecting = ref(false)

const expandedQrPeerId = ref('')
const copiedPeerId = ref('')

const isHostingThisGame = computed(() =>
  peerSession.isHost
  && peerSession.gameKey === props.gameKey
  && peerSession.state !== 'idle'
  && peerSession.state !== 'closed',
)

const activeInvites = computed<EncodedHublessInvite[]>(() =>
  isHostingThisGame.value && peerSession.mode === 'hubless' ? peerSession.hublessInvites : [],
)

const connectedCount = computed(() =>
  Object.values(peerSession.peerStates).filter(s => s === 'connected').length,
)

const stunOptions = computed(() => STUN_PRESETS.map(p => ({
  value: p.id,
  label: t(`peerStunPreset_${p.id}`),
})))

const inviteTargets = computed<PeerInviteTarget[]>(() => {
  if (props.seatUid) {
    const match = players.value.find(p => p.user_id === props.seatUid)
    return [{ actorId: props.seatUid, actorName: match?.character_name || props.seatUid }]
  }
  const targets: PeerInviteTarget[] = []
  const gmUid = players.value[0]?.user_id || ''
  for (const seat of players.value) {
    if (seat.user_id !== gmUid) {
      targets.push({ actorId: seat.user_id, actorName: seat.character_name || seat.user_id })
    }
  }
  const openSlots = Math.max(1, Math.min(5, maxPlayers.value - players.value.length))
  for (let i = 0; i < openSlots; i += 1) {
    targets.push({ actorName: t('peerNewPlayerNumber', { number: i + 1 }) })
  }
  return targets.slice(0, 5)
})

async function loadSeats() {
  if (!props.gameKey) return
  loadingSeats.value = true
  try {
    const [detail, chars] = await Promise.all([
      gamesApi.detail(props.gameKey),
      gamesApi.characters(props.gameKey),
    ])
    players.value = chars.players || []
    maxPlayers.value = Number(detail.max_players || 6)
  } catch {
    players.value = []
  } finally {
    loadingSeats.value = false
  }
}

function resolveIceOptions(): { stunUrls: string[]; iceServers?: RTCIceServer[]; relayUrls?: string[] } {
  const stunUrls = stunUrlsForPreset(stunPreset.value, customStun.value)
  const relayUrls = customRelays.value.trim() ? normalizeRelayUrls(customRelays.value) : undefined
  const iceServers: RTCIceServer[] = []
  if (turnUrl.value.trim()) {
    iceServers.push({
      urls: turnUrl.value.trim(),
      ...(turnUsername.value.trim() ? { username: turnUsername.value.trim() } : {}),
      ...(turnCredential.value.trim() ? { credential: turnCredential.value.trim() } : {}),
    })
  }
  return { stunUrls, iceServers: iceServers.length ? iceServers : undefined, relayUrls }
}

async function ensureMultiplayerReady(): Promise<boolean> {
  if (!props.gameKey) return false
  await gamesApi.claimGm(props.gameKey)
  if (props.soloMode) {
    const converted = await gamesApi.setMode(props.gameKey, false)
    if (converted?.ok === false) throw new Error(converted.error || t('peerConvertSoloFailed'))
    emit('mode-changed', false)
  }
  return true
}

async function startHublessRoom() {
  if (!props.gameKey || creating.value || !privacyAccepted.value) return
  creating.value = true
  try {
    await ensureMultiplayerReady()
    const { stunUrls, iceServers, relayUrls } = resolveIceOptions()
    peerSession.startHublessHost({
      gameKey: props.gameKey,
      gameTitle: props.gameTitle || props.gameKey,
      targets: inviteTargets.value,
      stunUrls,
      iceServers,
      relayUrls,
      experimentalScale: experimentalScale.value,
      localApi: (path, init) => api(path, init),
    })
    toast.success(t('directConnectRoomReady'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    creating.value = false
  }
}

async function generateManualOffer() {
  if (!props.gameKey || manualBusy.value) return
  manualBusy.value = true
  try {
    await ensureMultiplayerReady()
    const { stunUrls, iceServers } = resolveIceOptions()
    const res = await peerSession.createManualHostOffer({
      gameKey: props.gameKey,
      gameTitle: props.gameTitle || props.gameKey,
      target: inviteTargets.value[0],
      stunUrls,
      iceServers,
      localApi: (path, init) => api(path, init),
    })
    manualOfferCode.value = res.offerCode
    toast.success(t('directConnectManualOfferReady'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    manualBusy.value = false
  }
}

async function applyManualAnswer() {
  if (!manualAnswerInput.value.trim() || manualConnecting.value) return
  manualConnecting.value = true
  try {
    const answer = decodeManualAnswer(manualAnswerInput.value)
    await peerSession.acceptManualHostAnswer(answer)
    manualAnswerInput.value = ''
    toast.success(t('directConnectManualAnswerApplied'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    manualConnecting.value = false
  }
}

async function copyInvite(invite: EncodedHublessInvite) {
  if (await copyToClipboard(invite.inviteCode)) {
    copiedPeerId.value = invite.peerId
    toast.success(t('inviteCopied'))
    window.setTimeout(() => {
      if (copiedPeerId.value === invite.peerId) copiedPeerId.value = ''
    }, 1800)
  }
}

async function copyManualOffer() {
  if (manualOfferCode.value && await copyToClipboard(manualOfferCode.value)) {
    toast.success(t('inviteCopied'))
  }
}

function endDirectRoom() {
  peerSession.reset()
  manualOfferCode.value = ''
  manualAnswerInput.value = ''
  toast.info(t('directConnectRoomEnded'))
}

function seatStateLabel(peerId: string): string {
  const st = peerSession.peerStates[peerId] || 'waiting'
  if (st === 'connected') return t('directConnectSeatConnected')
  if (st === 'connecting') return t('directConnectSeatConnecting')
  if (st === 'closed' || st === 'error') return t('directConnectSeatClosed')
  return t('directConnectSeatWaiting')
}

watch(() => props.gameKey, () => { void loadSeats() })
onMounted(() => { void loadSeats() })
</script>

<template>
  <div class="space-y-4">
    <!-- Active Hubless Room Dashboard -->
    <template v-if="isHostingThisGame && peerSession.mode === 'hubless'">
      <div class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 p-3.5 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="flex items-center gap-2">
          <PlugZap class="h-4 w-4 text-[var(--accent-strong)]" />
          <span class="font-semibold text-[var(--text-primary)]">
            {{ t('directConnectActiveSummary', { connected: connectedCount, total: activeInvites.length }) }}
          </span>
        </div>
        <div class="flex items-center gap-2">
          <DfButton size="xs" variant="outline" @click="startHublessRoom">
            <RefreshCw class="h-3 w-3" /><span>{{ t('directConnectRegenerate') }}</span>
          </DfButton>
          <DfButton size="xs" variant="danger" data-testid="direct-connect-end-room" @click="endDirectRoom">
            <Unplug class="h-3 w-3" /><span>{{ t('directConnectEndRoom') }}</span>
          </DfButton>
        </div>
      </div>

      <p class="text-[11px] text-[var(--text-muted)]">{{ t('directConnectCloseModalKeepsAlive') }}</p>

      <div class="space-y-2.5 max-h-[300px] overflow-y-auto pr-1">
        <div
          v-for="inv in activeInvites"
          :key="inv.peerId"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 space-y-2"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2 text-xs">
              <Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
              <span class="font-semibold text-[var(--text-primary)]">{{ inv.actorName || t('peerNewPlayerNumber', { number: 1 }) }}</span>
              <span
                class="rounded-full px-2 py-0.5 text-[10px] font-medium"
                :class="peerSession.peerStates[inv.peerId] === 'connected'
                  ? 'bg-[var(--success-soft)] text-[var(--success)]'
                  : 'bg-[var(--bg-surface-3)] text-[var(--text-muted)]'"
              >
                {{ seatStateLabel(inv.peerId) }}
              </span>
            </div>
            <div class="flex items-center gap-1.5">
              <DfButton size="xs" variant="primary" @click="copyInvite(inv)">
                <Check v-if="copiedPeerId === inv.peerId" class="h-3 w-3" />
                <Copy v-else class="h-3 w-3" />
                <span>{{ t('copy') }}</span>
              </DfButton>
              <DfButton
                size="xs"
                variant="outline"
                :aria-label="t('directConnectShowQr')"
                @click="expandedQrPeerId = expandedQrPeerId === inv.peerId ? '' : inv.peerId"
              >
                <QrCode class="h-3 w-3" />
              </DfButton>
              <DfButton
                size="xs"
                variant="ghost"
                :aria-label="t('directConnectRevokeSeat')"
                @click="peerSession.revokePeer(inv.peerId)"
              >
                <Trash2 class="h-3 w-3 text-[var(--danger)]" />
              </DfButton>
            </div>
          </div>
          <p class="font-mono text-[10px] text-[var(--text-muted)] truncate">{{ inv.inviteCode }}</p>
          <div v-if="expandedQrPeerId === inv.peerId" class="flex justify-center pt-1">
            <DfQrCode :value="inv.inviteCode" :size="148" />
          </div>
        </div>
      </div>
    </template>

    <!-- Create New Hubless Direct Connect Room -->
    <template v-else>
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-4 space-y-3">
        <div class="flex items-start gap-2.5">
          <PlugZap class="h-4 w-4 text-[var(--accent-strong)] shrink-0 mt-0.5" />
          <div class="space-y-1 text-xs">
            <p class="font-semibold text-[var(--text-primary)]">{{ t('directConnectHublessTitle') }}</p>
            <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('directConnectHublessDesc') }}</p>
          </div>
        </div>

        <div class="flex items-start justify-between gap-3 text-xs text-[var(--text-secondary)]">
          <span class="leading-relaxed">{{ t('directConnectPrivacyConsent') }}</span>
          <DfSwitch v-model="privacyAccepted" data-testid="direct-connect-privacy-check" />
        </div>

        <DfButton
          data-testid="direct-connect-create-btn"
          size="sm"
          variant="primary"
          :loading="creating || loadingSeats"
          :disabled="!privacyAccepted || !inviteTargets.length"
          class="w-full"
          @click="startHublessRoom"
        >
          <PlugZap class="h-3.5 w-3.5" />
          <span>{{ t('directConnectCreateRoomBtn', { count: inviteTargets.length }) }}</span>
        </DfButton>
      </div>
    </template>

    <!-- Collapsed Advanced Network Settings & Zero-Third-Party Manual Pairing (HANDOFF §5, §6) -->
    <details class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 text-xs">
      <summary class="cursor-pointer font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center gap-1.5 select-none">
        <Shield class="h-3.5 w-3.5" />
        <span>{{ t('directConnectAdvancedSummary') }}</span>
      </summary>

      <div class="mt-3 pt-3 border-t border-[var(--border-subtle)] space-y-3">
        <!-- Manual Zero-Third-Party Pairing (T02) -->
        <div class="space-y-2">
          <p class="font-semibold text-[var(--text-primary)]">{{ t('directConnectManualTitle') }}</p>
          <p class="text-[11px] text-[var(--text-muted)]">{{ t('directConnectManualDesc') }}</p>
          <DfButton size="xs" variant="outline" :loading="manualBusy" data-testid="direct-connect-manual-offer-btn" @click="generateManualOffer">
            {{ t('directConnectManualGenerateBtn') }}
          </DfButton>

          <div v-if="manualOfferCode" class="space-y-2 pt-1">
            <div class="flex items-center gap-2">
              <DfInput :model-value="manualOfferCode" readonly size="sm" class="font-mono text-[11px]" />
              <DfButton size="xs" variant="primary" @click="copyManualOffer">
                <Copy class="h-3 w-3" /><span>{{ t('copy') }}</span>
              </DfButton>
            </div>
            <div class="flex items-center gap-2">
              <DfInput
                v-model="manualAnswerInput"
                size="sm"
                :placeholder="t('directConnectManualAnswerPlaceholder')"
                class="font-mono text-[11px]"
              />
              <DfButton
                size="xs"
                variant="primary"
                :loading="manualConnecting"
                :disabled="!manualAnswerInput.trim()"
                @click="applyManualAnswer"
              >
                {{ t('directConnectManualConnectBtn') }}
              </DfButton>
            </div>
          </div>
        </div>

        <!-- STUN / TURN / Custom Relay Overrides -->
        <div class="pt-3 border-t border-[var(--border-subtle)] space-y-2.5">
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
            <DfSwitch v-model="experimentalScale" />
          </div>
        </div>
      </div>
    </details>
  </div>
</template>

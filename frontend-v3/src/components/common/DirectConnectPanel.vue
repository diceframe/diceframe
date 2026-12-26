<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { PlugZap, RefreshCw } from 'lucide-vue-next'
import DirectConnectActiveRoom from '@/components/common/DirectConnectActiveRoom.vue'
import DirectConnectAdvancedSection from '@/components/common/DirectConnectAdvancedSection.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { api, errorMessage } from '@/api/client'
import { gamesApi } from '@/api/endpoints'
import type { PlayerSeat } from '@/api/types'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { peerErrorI18nKey } from '@/peer/errorText'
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
const gameGmUid = ref('')
const fetchedGameTitle = ref('')
const maxPlayers = ref(6)
const loadingSeats = ref(false)
const creating = ref(false)
const privacyAccepted = ref(false)
const hublessError = ref('')

// Advanced network settings (collapsed by default; multi-STUN improves NAT traversal out of the box)
const stunPreset = ref<StunPresetId>('multi')
const customStun = ref('')
const customRelays = ref('')
const turnUrl = ref('')
const turnUsername = ref('')
const turnCredential = ref('')
const experimentalScale = ref(false)
const manualOpen = ref(false)
const manualUseIce = ref(false)
const probingRelays = ref(false)
const lastTriedRelays = ref<string[]>([])

// Manual zero-third-party pairing state
const manualBusy = ref(false)
const selectedManualTarget = ref('0')
const manualOfferCode = ref('')
const manualAnswerInput = ref('')
const manualConnecting = ref(false)

const expandedQrPeerId = ref('')
const copiedPeerId = ref('')

const isHostingThisGame = computed(() =>
  peerSession.isHost
  && peerSession.gameKey === props.gameKey
  && peerSession.state !== 'idle'
  && peerSession.state !== 'closed'
  && peerSession.state !== 'error',
)

const hasPendingRestoreForGame = computed(() =>
  !isHostingThisGame.value && peerSession.pendingHostRestore?.gameKey === props.gameKey,
)

function retrySavedHostRoom() {
  hublessError.value = ''
  if (!peerSession.retryHostRestore(api)) {
    toast.info(t('peerRoomGone'))
  }
}

const activeInvites = computed<EncodedHublessInvite[]>(() =>
  isHostingThisGame.value && peerSession.mode === 'hubless' ? peerSession.hublessInvites : [],
)

const activeManualSeats = computed(() =>
  isHostingThisGame.value && peerSession.mode === 'manual' ? peerSession.manualSeats : [],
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
  const gmUid = gameGmUid.value || players.value[0]?.user_id || ''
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

const manualTargetOptions = computed(() =>
  inviteTargets.value.map((target, idx) => ({
    value: String(idx),
    label: `${target.actorName || t('peerNewPlayerNumber', { number: idx + 1 })} · ${target.actorId ? t('peerExistingPlayer') : t('peerNewPlayerSeat')}`,
  })),
)

async function loadSeats() {
  if (!props.gameKey) return
  loadingSeats.value = true
  try {
    const [detail, chars] = await Promise.all([
      gamesApi.detail(props.gameKey),
      gamesApi.characters(props.gameKey),
    ])
    players.value = chars.players || []
    gameGmUid.value = String(detail.gm_uid || '')
    fetchedGameTitle.value = String(detail.world_name || '')
    maxPlayers.value = Number(detail.max_players || 6)
  } catch {
    players.value = []
    gameGmUid.value = ''
  } finally {
    loadingSeats.value = false
  }
}

function loadHostNetworkSettings(key: string) {
  const network = peerSession.getHublessHostNetwork(key)
  const urls = network?.stunUrls
  const preset = urls && STUN_PRESETS.find(p =>
    p.id !== 'custom' && p.urls.length === urls.length && p.urls.every((url, i) => url === urls[i]),
  )
  stunPreset.value = preset?.id ?? (urls ? 'custom' : 'multi')
  customStun.value = stunPreset.value === 'custom' ? urls?.join(', ') ?? '' : ''
  customRelays.value = network?.relaySelectionMode === 'custom' ? network.relayUrls?.join(', ') ?? '' : ''
  const turn = network?.iceServers?.[0]
  turnUrl.value = typeof turn?.urls === 'string' ? turn.urls : turn?.urls[0] ?? ''
  turnUsername.value = turn?.username ?? ''
  turnCredential.value = turn?.credential ?? ''
  experimentalScale.value = Boolean(network?.experimentalScale)
  manualUseIce.value = false
}

function resolveIceOptions(): { stunUrls: string[]; iceServers?: RTCIceServer[] } {
  const stunUrls = stunUrlsForPreset(stunPreset.value, customStun.value)
  const url = turnUrl.value.trim()
  const iceServers = url ? [{
    urls: url,
    ...(turnUsername.value.trim() ? { username: turnUsername.value.trim() } : {}),
    ...(turnCredential.value.trim() ? { credential: turnCredential.value.trim() } : {}),
  }] : undefined
  return { stunUrls, iceServers }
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

const isCustomRelayMode = computed(() => Boolean(customRelays.value.trim()))

const effectiveHublessError = computed(() => {
  if (hasPendingRestoreForGame.value) return ''
  if (hublessError.value) return hublessError.value
  const matchesGame = peerSession.errorGameKey
    ? peerSession.errorGameKey === props.gameKey
    : (!peerSession.gameKey || peerSession.gameKey === props.gameKey)
  if (peerSession.state === 'error' && peerSession.mode === 'hubless' && matchesGame) {
    return formatHublessError(new Error(peerSession.stateDetail || 'relay-failed'))
  }
  return ''
})

function formatHublessError(err: unknown): string {
  const raw = err instanceof Error ? err.message : errorMessage(err)
  if (raw === 'all_relays_unreachable' || raw === 'relay-failed') {
    return t('directConnectAllRelaysUnreachable')
  }
  if (raw.includes('hubless_insecure_context')) {
    return t('directConnectRequiresHttps')
  }
  const peerKey = peerErrorI18nKey(raw)
  if (peerKey) return t(peerKey)
  return errorMessage(err)
}

function switchToManualFallback() {
  manualOpen.value = true
  peerSession.cancelHublessHostPreparation()
  hublessError.value = ''
  if (peerSession.state === 'error') peerSession.reset()
}

async function startHublessRoom(options: { rotateRelays?: boolean } = {}) {
  const consented = privacyAccepted.value || isHostingThisGame.value || Boolean(options.rotateRelays && effectiveHublessError.value)
  const gameKey = props.gameKey
  if (!gameKey || creating.value || !consented) return
  if (options.rotateRelays && isHostingThisGame.value && connectedCount.value > 0) {
    const ok = await toast.confirm({
      title: isCustomRelayMode.value ? t('directConnectRegenerate') : t('directConnectRotateRelays'),
      content: t('directConnectRotateConfirm', { count: connectedCount.value }),
    })
    if (!ok || creating.value || props.gameKey !== gameKey) return
  }
  privacyAccepted.value = true
  creating.value = true
  hublessError.value = ''
  try {
    await ensureMultiplayerReady()
    if (props.gameKey !== gameKey) return
    const { stunUrls, iceServers } = resolveIceOptions()
    const relayUrls = customRelays.value.trim() ? normalizeRelayUrls(customRelays.value) : undefined
    const excludeRelays = options.rotateRelays && !relayUrls?.length
      ? [...new Set([...lastTriedRelays.value, ...peerSession.lastRelays, ...peerSession.activeRelays])].slice(-22)
      : undefined
    probingRelays.value = !relayUrls?.length
    await peerSession.startHublessHost({
      gameKey,
      gameTitle: props.gameTitle || fetchedGameTitle.value || props.gameKey,
      targets: inviteTargets.value,
      stunUrls,
      iceServers,
      relayUrls,
      excludeRelays,
      experimentalScale: experimentalScale.value,
      localApi: (path, init) => api(path, init),
    })
    lastTriedRelays.value = [...new Set([...lastTriedRelays.value, ...peerSession.activeRelays])].slice(-22)
    toast.success(
      options.rotateRelays && !relayUrls?.length ? t('directConnectRelaysRotated') : t('directConnectRoomReady'),
    )
  } catch (err) {
    if ((err instanceof Error && err.name === 'AbortError') || props.gameKey !== gameKey) return
    if (peerSession.lastRelays.length) {
      lastTriedRelays.value = [...new Set([...lastTriedRelays.value, ...peerSession.lastRelays])].slice(-22)
    }
    const msg = formatHublessError(err)
    hublessError.value = msg
    toast.error(msg)
  } finally {
    probingRelays.value = false
    creating.value = false
  }
}

async function generateManualOffer() {
  if (!props.gameKey || manualBusy.value) return
  manualBusy.value = true
  try {
    await ensureMultiplayerReady()
    const { stunUrls, iceServers } = manualUseIce.value ? resolveIceOptions() : { stunUrls: [], iceServers: undefined }
    const idx = Math.max(0, Math.min(inviteTargets.value.length - 1, Number(selectedManualTarget.value) || 0))
    const res = await peerSession.createManualHostOffer({
      gameKey: props.gameKey,
      gameTitle: props.gameTitle || fetchedGameTitle.value || props.gameKey,
      target: inviteTargets.value[idx],
      stunUrls,
      iceServers,
      localApi: (path, init) => api(path, init),
    })
    manualOfferCode.value = res.offerCode
    toast.success(t('directConnectManualOfferReady'))
  } catch (err) {
    toast.error(formatHublessError(err))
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
    toast.error(formatHublessError(err))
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

async function copyManualOffer(code = manualOfferCode.value) {
  if (code && await copyToClipboard(code)) {
    toast.success(t('inviteCopied'))
  }
}

async function endDirectRoom() {
  if (isHostingThisGame.value && connectedCount.value > 0) {
    const ok = await toast.confirm({
      title: t('directConnectEndRoom'),
      content: t('directConnectHostEndConfirm', { count: connectedCount.value }),
    })
    if (!ok) return
  }
  peerSession.reset()
  hublessError.value = ''
  lastTriedRelays.value = []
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

watch(() => props.gameKey, (key) => {
  peerSession.cancelHublessHostPreparation()
  loadHostNetworkSettings(key)
  lastTriedRelays.value = []
  hublessError.value = ''
  void loadSeats()
})
onMounted(() => {
  loadHostNetworkSettings(props.gameKey)
  void loadSeats()
})
</script>

<template>
  <div class="space-y-3.5">
    <!-- Active Hubless Room Dashboard -->
    <template v-if="isHostingThisGame && peerSession.mode === 'hubless' && activeInvites.length">
      <DirectConnectActiveRoom
        :invites="activeInvites"
        :connected-count="connectedCount"
        :creating="creating"
        :is-custom-relay-mode="isCustomRelayMode"
        :active-relays="peerSession.activeRelays"
        :relay-statuses="peerSession.relayStatuses"
        :diagnostic="peerSession.diagnostic"
        :relay-selection-mode="peerSession.relaySelectionMode"
        :peer-states="peerSession.peerStates"
        :copied-peer-id="copiedPeerId"
        :expanded-qr-peer-id="expandedQrPeerId"
        :seat-state-label="seatStateLabel"
        @rotate-relays="startHublessRoom({ rotateRelays: true })"
        @end-room="endDirectRoom"
        @copy-invite="copyInvite"
        @toggle-qr="expandedQrPeerId = expandedQrPeerId === $event ? '' : $event"
        @revoke-peer="peerSession.revokePeer($event)"
      />
    </template>

    <!-- Create New Hubless Direct Connect Room -->
    <template v-else>
      <div v-if="hasPendingRestoreForGame" data-testid="direct-connect-restore-card" class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[color-mix(in_srgb,var(--warning)_10%,var(--bg-surface-2))] p-3.5 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span class="text-[var(--text-primary)] leading-relaxed">{{ t('directConnectPanelRestoreHint') }}</span>
        <div class="flex items-center gap-1.5">
          <DfButton size="xs" variant="primary" :loading="peerSession.restoringHost" data-testid="direct-connect-restore-btn" @click="retrySavedHostRoom">
            <RefreshCw class="h-3 w-3" /><span>{{ t('directConnectHostRetryBtn') }}</span>
          </DfButton>
          <DfButton size="xs" variant="outline" @click="endDirectRoom">
            <span>{{ t('directConnectEndRoom') }}</span>
          </DfButton>
        </div>
      </div>
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-4 space-y-3.5">
        <div class="flex items-start gap-2.5">
          <PlugZap class="h-4 w-4 text-[var(--accent-strong)] shrink-0 mt-0.5" />
          <div class="space-y-1 text-xs">
            <p class="font-semibold text-[var(--text-primary)]">{{ t('directConnectHublessTitle') }}</p>
            <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('directConnectHublessDesc') }}</p>
            <p class="text-[11px] text-[var(--text-muted)] leading-relaxed">{{ t('directConnectNoGuaranteeHint') }}</p>
          </div>
        </div>

        <label class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 px-3 py-2 flex items-center justify-between gap-3 text-xs text-[var(--text-secondary)] cursor-pointer">
          <span class="leading-relaxed">{{ t('directConnectPrivacyConsent') }}</span>
          <DfSwitch v-model="privacyAccepted" data-testid="direct-connect-privacy-check" />
        </label>

        <div
          v-if="effectiveHublessError"
          data-testid="direct-connect-error"
          class="rounded-lg bg-[var(--danger-soft)] px-3 py-2.5 text-xs text-[var(--danger)] space-y-2"
          role="alert"
        >
          <p class="leading-relaxed">{{ effectiveHublessError }}</p>
          <div class="flex flex-wrap items-center gap-2">
            <DfButton
              size="xs"
              variant="outline"
              :loading="creating"
              data-testid="direct-connect-retry-relays-btn"
              @click="startHublessRoom({ rotateRelays: true })"
            >
              <RefreshCw class="h-3 w-3" /><span>{{ t('directConnectRetryNewRelays') }}</span>
            </DfButton>
            <DfButton
              size="xs"
              variant="primary"
              data-testid="direct-connect-fallback-manual-btn"
              @click="switchToManualFallback"
            >
              <span>{{ t('directConnectFallbackManual') }}</span>
            </DfButton>
          </div>
        </div>

        <DfButton
          data-testid="direct-connect-create-btn"
          size="md"
          variant="primary"
          :loading="creating || loadingSeats"
          :disabled="!privacyAccepted || !inviteTargets.length"
          class="w-full"
          @click="startHublessRoom()"
        >
          <PlugZap class="h-3.5 w-3.5" />
          <span>{{ probingRelays ? t('directConnectProbingRelays') : t('directConnectCreateRoomBtn', { count: inviteTargets.length }) }}</span>
        </DfButton>
      </div>
    </template>

    <DirectConnectAdvancedSection
      v-model:manual-open="manualOpen"
      v-model:manual-use-ice="manualUseIce"
      v-model:selected-manual-target="selectedManualTarget"
      v-model:manual-answer-input="manualAnswerInput"
      v-model:stun-preset="stunPreset"
      v-model:custom-stun="customStun"
      v-model:custom-relays="customRelays"
      v-model:turn-url="turnUrl"
      v-model:turn-username="turnUsername"
      v-model:turn-credential="turnCredential"
      v-model:experimental-scale="experimentalScale"
      :manual-target-options="manualTargetOptions"
      :manual-busy="manualBusy"
      :manual-offer-code="manualOfferCode"
      :manual-connecting="manualConnecting"
      :active-manual-seats="activeManualSeats"
      :peer-states="peerSession.peerStates"
      :stun-options="stunOptions"
      :seat-state-label="seatStateLabel"
      @generate-manual-offer="generateManualOffer"
      @apply-manual-answer="applyManualAnswer"
      @copy-manual-offer="copyManualOffer"
      @revoke-peer="peerSession.revokePeer($event)"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { AlertTriangle, Copy, Link2, LogIn, PlugZap, RefreshCw, Shield, Unplug, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import PeerGuestTab, { type GuestStunChoice } from './PeerGuestTab.vue'
import { ApiError, api, errorMessage } from '@/api/client'
import { catalogApi, gamesApi } from '@/api/endpoints'
import type { GameSummary, PlayerSeat, RendezvousRoomResponse } from '@/api/types'
import { classifyJoinInvitation } from '@/features/peer/joinInvitation'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { peerErrorI18nKey } from '@/peer/errorText'
import {
  STUN_PRESETS,
  decodePeerInvite,
  encodePeerInvites,
  stunUrlsForPreset,
  type EncodedPeerInvite,
  type PeerInviteTarget,
  type StunPresetId,
} from '@/peer/inviteCode'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()
const peerSession = usePeerSessionStore()

const activeTab = ref<'host' | 'guest'>(route.query.mode === 'guest' ? 'guest' : 'host')
const games = ref<GameSummary[]>([])
const selectedGameKey = ref('')
const selectedPlayers = ref<PlayerSeat[]>([])
const playersLoading = ref(false)
const stunPreset = ref<StunPresetId>('cloudflare')
const customStun = ref('')
const guestStunChoice = ref<GuestStunChoice>('invite')
const guestCustomStun = ref('')
const privacyConsent = ref(false)
const loading = ref(false)
const creating = ref(false)
const showSoloConfirm = ref(false)

// Rendezvous server config (fail-closed on entry_visible)
const configLoaded = ref(false)
const entryVisible = ref(false)
const hubMaxPeersPerRoom = ref(6)
const hubRetryAfter = ref(15)
const hubLoadLevel = ref<'normal' | 'busy' | 'nearly_full'>('normal')

const invites = ref<EncodedPeerInvite[]>([])
const activeRoomCode = ref('')
const guestCodeInput = ref(typeof route.query.invite === 'string' ? route.query.invite : '')
const joining = ref(false)
const enteringGame = ref(false)

const sessionActive = computed(() =>
  peerSession.state === 'signaling' || peerSession.state === 'waiting' || peerSession.state === 'connecting' || peerSession.state === 'connected',
)
const selectedGame = computed(() => games.value.find(g => g.game_key === selectedGameKey.value) || null)
const selectedHostUserId = computed(() => String(selectedGame.value?.gm_uid || '') || selectedPlayers.value[0]?.user_id || '')
const existingGuestPlayers = computed(() => selectedPlayers.value.filter(p => p.user_id !== selectedHostUserId.value))
const openSlotsFor = (game: GameSummary | null) => (game ? Math.max(0, Number(game.max_players || 6) - Number(game.player_count || 0)) : 0)

const automaticInviteTargets = computed<PeerInviteTarget[]>(() => {
  const game = selectedGame.value
  if (!game) return []
  const targets: PeerInviteTarget[] = existingGuestPlayers.value.map(p => ({ actorId: p.user_id, actorName: p.character_name || p.user_id }))
  for (let i = 0; i < openSlotsFor(game); i += 1) targets.push({ actorName: t('peerNewPlayerNumber', { number: i + 1 }) })
  return targets.slice(0, Math.max(0, hubMaxPeersPerRoom.value - 1))
})
const roomPeerCount = computed(() => automaticInviteTargets.value.length + 1)
const hasInviteCapacity = computed(() => automaticInviteTargets.value.length > 0)

const currentStepIndex = computed(() => {
  if (peerSession.connected) return 3
  if (sessionActive.value) return 2
  if (activeTab.value === 'host' && invites.value.length > 0) return 1
  if (activeTab.value === 'guest' && classifyJoinInvitation(guestCodeInput.value).kind === 'peer') return 1
  return 0
})

let playerLoadSeq = 0
async function loadSelectedPlayers(gameKey: string) {
  const seq = ++playerLoadSeq
  selectedPlayers.value = []
  if (!gameKey) {
    playersLoading.value = false
    return
  }
  playersLoading.value = true
  try {
    const res = await gamesApi.characters(gameKey)
    if (seq === playerLoadSeq) selectedPlayers.value = res.players || []
  } catch (err) {
    if (seq === playerLoadSeq) toast.error(errorMessage(err))
  } finally {
    if (seq === playerLoadSeq) playersLoading.value = false
  }
}
watch(selectedGameKey, (gk) => { void loadSelectedPlayers(gk) })

async function load() {
  loading.value = true
  try {
    const [gRes, cfgRes] = await Promise.allSettled([gamesApi.list(), catalogApi.rendezvousConfig()])
    if (gRes.status === 'fulfilled') {
      games.value = gRes.value.games || []
      if (!selectedGameKey.value && games.value.length) selectedGameKey.value = games.value[0]!.game_key
    }
    if (cfgRes.status === 'fulfilled') {
      const cfg = cfgRes.value as Record<string, unknown>
      entryVisible.value = cfg.entry_visible === true
      hubMaxPeersPerRoom.value = Math.max(2, Math.min(6, Number(cfg.max_peers_per_room) || 6))
      hubRetryAfter.value = Math.max(1, Number(cfg.retry_after) || 15)
      hubLoadLevel.value = cfg.load_level === 'busy' || cfg.load_level === 'nearly_full' ? cfg.load_level : 'normal'
    } else {
      entryVisible.value = false
    }
    configLoaded.value = true
  } finally { loading.value = false }
}

function requestCreateHostRoom() {
  if (!entryVisible.value || !selectedGameKey.value || !privacyConsent.value || sessionActive.value || playersLoading.value) return
  const game = selectedGame.value
  if (!game) return
  if (!hasInviteCapacity.value) { toast.error(t('peerNoInviteCapacity')); return }
  if (game.solo_mode !== false) { showSoloConfirm.value = true; return }
  void executeCreateHostRoom(false)
}

function formatPeerErrorDetail(detail: string): string {
  const peerKey = peerErrorI18nKey(detail)
  return peerKey ? t(peerKey) : detail
}

function formatPeerError(err: unknown): string {
  if (err instanceof ApiError && err.code === 'rendezvous_busy') {
    return t('peerBusyRetry', { seconds: err.retryAfter || hubRetryAfter.value })
  }
  if (err instanceof Error && err.message === 'invalid_stun_url') return t('peerStunInvalid')
  if (err instanceof Error && err.message === 'too_many_stun_urls') return t('peerStunTooMany')
  const raw = err instanceof Error ? err.message : ''
  const peerKey = peerErrorI18nKey(raw)
  if (peerKey) return t(peerKey)
  return errorMessage(err)
}

async function executeCreateHostRoom(convertSolo: boolean) {
  showSoloConfirm.value = false
  const game = selectedGame.value
  if (!game || !selectedGameKey.value) return
  creating.value = true
  try {
    await gamesApi.claimGm(selectedGameKey.value)
    if (convertSolo) {
      const converted = await gamesApi.setMode(selectedGameKey.value, false)
      if (converted.ok === false || converted.solo_mode !== false) throw new Error(converted.error || t('peerConvertSoloFailed'))
      game.solo_mode = false
    }
    const stunUrls = stunUrlsForPreset(stunPreset.value, customStun.value)
    const targets = automaticInviteTargets.value
    const raw = (await catalogApi.createRendezvousRoom(targets.length + 1)) as unknown as RendezvousRoomResponse
    activeRoomCode.value = raw.room_code || ''
    invites.value = raw.invitations?.length ? encodePeerInvites(raw, stunUrls, selectedGameKey.value, targets) : []
    const guestActorIds = Object.fromEntries(
      (raw.invitations || []).map((inv, idx) => [inv.peer_id, targets[idx]?.actorId || ''] as const).filter(([, actorId]) => Boolean(actorId)),
    )
    if (raw.host_peer_id && raw.host_token && raw.websocket_url) {
      peerSession.startMulti({
        isHost: true, localPeerId: raw.host_peer_id, token: raw.host_token, hostPeerId: raw.host_peer_id,
        guestPeerIds: (raw.invitations || []).map(i => i.peer_id), roomCode: raw.room_code, websocketUrl: raw.websocket_url,
        stunUrls, gameKey: selectedGameKey.value, guestActorIds, localApi: (path: string, init?: RequestInit) => api(path, init),
      })
    }
    toast.success(t('peerCreateRoom'))
  } catch (err) {
    const msg = formatPeerError(err)
    peerSession.updateState('error', msg)
    toast.error(msg)
  } finally { creating.value = false }
}

function joinAsGuest() {
  if (!entryVisible.value || !privacyConsent.value || sessionActive.value || joining.value) return
  const invCheck = classifyJoinInvitation(guestCodeInput.value)
  if (invCheck.kind !== 'peer') { toast.error(t('peerInvalidInvite')); return }
  joining.value = true
  try {
    const inv = decodePeerInvite(invCheck.code)
    if (Date.parse(inv.expiresAt) <= Date.now()) throw new Error(t('peerInviteExpired'))
    const stunUrls = guestStunChoice.value === 'invite' ? [...inv.stunUrls] : stunUrlsForPreset(guestStunChoice.value, guestCustomStun.value)
    peerSession.startMulti({
      isHost: false, localPeerId: inv.peerId, token: inv.guestToken, hostPeerId: inv.hostPeerId,
      guestPeerIds: [inv.peerId], roomCode: inv.roomCode, websocketUrl: inv.websocketUrl, stunUrls,
      gameKey: inv.gameKey, assignedActorId: inv.actorId,
    })
  } catch (err) {
    const msg = formatPeerError(err)
    peerSession.updateState('error', msg)
    toast.error(msg)
  } finally { joining.value = false }
}

async function enterGame() {
  if (!peerSession.connected || !peerSession.gameKey || enteringGame.value) return
  enteringGame.value = true
  try {
    if (peerSession.isHost) { await router.push({ name: 'play', query: { game: peerSession.gameKey } }); return }
    if (peerSession.actorId) {
      const rebound = await peerSession.rebindIdentity()
      if (rebound && peerSession.actorId) {
        await router.push({ name: 'play', query: { game: peerSession.gameKey, user: peerSession.actorId, share: '1', peer: '1' } })
        return
      }
      toast.error(t('peerAssignedIdentityFailed'))
    }
    await router.push({ name: 'join', query: { game: peerSession.gameKey, share: '1', peer: '1' } })
  } finally { enteringGame.value = false }
}

function selectTab(next: 'host' | 'guest') {
  if (sessionActive.value) return
  peerSession.reset()
  activeTab.value = next
  invites.value = []
  activeRoomCode.value = ''
}

function disconnectPeer() {
  peerSession.reset()
  invites.value = []
  activeRoomCode.value = ''
  toast.info(t('peerDisconnect'))
}

async function copyText(text: string) {
  if (await copyToClipboard(text)) toast.success(t('peerInviteCopied'))
}

async function copyAllInvites() {
  const joined = invites.value.map((item, i) => `${item.actorName || t('peerNewPlayerNumber', { number: i + 1 })}: ${item.inviteCode}`).join('\n\n')
  if (joined && await copyToClipboard(joined)) toast.success(t('peerAllInvitesCopied'))
}

onMounted(load)
</script>

<template>
  <DfPageShell eyebrow="PEER RENDEZVOUS" :title="t('peerConnectTitle')" :subtitle="t('peerConnectSubtitle')">
    <template #actions>
      <DfButton v-if="peerSession.state !== 'idle'" size="sm" variant="danger" @click="disconnectPeer"><Unplug class="h-4 w-4" /><span>{{ t('peerDisconnect') }}</span></DfButton>
      <DfButton size="sm" :loading="loading" @click="load"><RefreshCw class="h-4 w-4" /><span>{{ t('refresh') }}</span></DfButton>
    </template>

    <div v-if="configLoaded && !entryVisible" class="rounded-2xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] px-4 py-3 flex items-center gap-2.5 text-xs text-[var(--warning)]" role="alert">
      <AlertTriangle class="h-4 w-4 shrink-0" /><span>{{ t('friendJoinPeerUnavailable') }}</span>
    </div>

    <div class="grid grid-cols-2 sm:grid-cols-4 gap-2">
      <div v-for="(stepLabel, idx) in [t('peerStepSetup'), t('peerStepInvite'), t('peerStepConnect'), t('peerStepEnter')]" :key="idx" class="rounded-xl border px-3.5 py-2.5 text-xs font-medium transition-colors" :class="idx <= currentStepIndex ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/55 text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]'">
        {{ stepLabel }}
      </div>
    </div>

    <section v-if="peerSession.state !== 'idle'" class="rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 px-5 py-4 flex flex-wrap items-center justify-between gap-3 text-xs">
      <div class="flex items-center gap-2.5">
        <PlugZap class="h-4 w-4 text-[var(--accent-strong)]" />
        <div>
          <strong class="text-[var(--text-primary)]">{{ peerSession.isHost ? t('peerHostTab') : t('peerGuestTab') }} · {{ peerSession.roomCode || activeRoomCode }}</strong>
          <span class="block text-[11px] text-[var(--text-secondary)]">{{ t(`peerState_${peerSession.state}`) }} · {{ peerSession.gameKey }}</span>
          <span v-if="peerSession.stateDetail" class="block text-[11px] text-[var(--danger)]">{{ formatPeerErrorDetail(peerSession.stateDetail) }}</span>
        </div>
      </div>
      <div class="flex gap-2">
        <DfButton v-if="peerSession.connected && peerSession.gameKey" size="xs" variant="primary" :loading="enteringGame" @click="enterGame"><LogIn class="h-3.5 w-3.5" /><span>{{ t('peerEnterGame') }}</span></DfButton>
        <DfButton size="xs" variant="danger" @click="disconnectPeer">{{ t('peerDisconnect') }}</DfButton>
      </div>
    </section>

    <div class="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_320px] gap-6 items-start">
      <div class="space-y-4 min-w-0">
        <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1">
          <button type="button" :disabled="sessionActive" class="h-8 px-4 rounded-lg text-xs font-semibold cursor-pointer disabled:opacity-50" :class="activeTab === 'host' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="selectTab('host')">{{ t('peerHostTab') }}</button>
          <button type="button" :disabled="sessionActive" class="h-8 px-4 rounded-lg text-xs font-semibold cursor-pointer disabled:opacity-50" :class="activeTab === 'guest' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="selectTab('guest')">{{ t('peerGuestTab') }}</button>
        </div>

        <section v-if="activeTab === 'host'" class="df-glass-panel rounded-2xl p-6 space-y-5">
          <div class="space-y-1.5">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('peerGame') }}</label>
            <DfSelect v-model="selectedGameKey" size="md" :disabled="sessionActive">
              <option value="">{{ t('peerSelectGame') }}</option>
              <option v-for="g in games" :key="g.game_key" :value="g.game_key">{{ g.world_name || g.game_key }}{{ g.solo_mode === false ? '' : ` · ${t('peerSoloSave')}` }}</option>
            </DfSelect>
            <p class="text-[11px] text-[var(--text-muted)]">{{ games.length ? t('peerGameHint') : t('peerNoMultiplayerGames') }}</p>
          </div>

          <div v-if="selectedGame && !playersLoading && hasInviteCapacity" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 space-y-2 text-xs">
            <div class="flex items-center justify-between gap-2">
              <strong class="inline-flex items-center gap-1.5 text-[var(--text-primary)]"><Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" /><span>{{ t('peerRoomBatchTitle', { count: automaticInviteTargets.length }) }}</span></strong>
              <span class="font-mono text-[11px] text-[var(--text-muted)]">{{ t('peerHubLoad') }}: {{ t(`peerLoad_${hubLoadLevel}`) }}</span>
            </div>
            <p class="text-[11px] text-[var(--text-muted)]">{{ t('peerCapacityHint', { used: String(Number(selectedGame.player_count || 0)), total: String(Number(selectedGame.max_players || 6)), existing: String(existingGuestPlayers.length), slots: String(openSlotsFor(selectedGame)), max: String(roomPeerCount) }) }}</p>
            <div class="flex flex-wrap gap-1.5">
              <span v-for="(target, i) in automaticInviteTargets" :key="target.actorId || `slot-${i}`" class="px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)]">
                {{ target.actorName }} · {{ target.actorId ? t('peerExistingPlayer') : t('peerNewPlayerSeat') }}
              </span>
            </div>
          </div>
          <p v-else-if="selectedGame && !playersLoading" class="text-xs text-[var(--danger)]">{{ t('peerNoInviteCapacity') }}</p>

          <div class="space-y-2">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('peerStunServer') }}</label>
            <div class="flex flex-wrap gap-1.5">
              <button v-for="p in STUN_PRESETS" :key="p.id" type="button" :disabled="sessionActive" class="h-7 px-3 rounded-lg border text-xs cursor-pointer disabled:opacity-50" :class="stunPreset === p.id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'" @click="stunPreset = p.id">
                {{ t(`peerStunPreset_${p.id}`) }}
              </button>
            </div>
            <DfInput v-if="stunPreset === 'custom'" v-model="customStun" :placeholder="t('peerStunCustomPlaceholder')" :disabled="sessionActive" />
          </div>

          <label class="flex items-start gap-2.5 text-xs text-[var(--text-secondary)] cursor-pointer select-none">
            <input v-model="privacyConsent" type="checkbox" class="mt-0.5 accent-[var(--accent)]" />
            <span>{{ t('peerDirectConsent') }} <RouterLink to="/legal/privacy" class="ml-1 text-[var(--accent-strong)] underline">{{ t('legalPrivacyTitle') }}</RouterLink></span>
          </label>

          <div class="flex justify-end">
            <DfButton size="md" variant="primary" :loading="creating" :disabled="!entryVisible || !selectedGameKey || playersLoading || !hasInviteCapacity || !privacyConsent || sessionActive" @click="requestCreateHostRoom">
              <Link2 class="h-4 w-4" /><span>{{ t('peerCreateRoom') }}</span>
            </DfButton>
          </div>

          <div v-if="invites.length" class="space-y-3 pt-4 border-t border-[var(--border-subtle)]">
            <div class="flex items-center justify-between">
              <strong class="text-xs font-semibold text-[var(--accent-strong)]">{{ t('peerInvitesReadyTitle', { count: invites.length }) }}</strong>
              <DfButton v-if="invites.length > 1" size="xs" variant="outline" @click="copyAllInvites"><Copy class="h-3.5 w-3.5" /><span>{{ t('peerCopyAllInvites') }}</span></DfButton>
            </div>
            <div v-for="(inv, idx) in invites" :key="inv.peerId" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 flex items-center justify-between gap-3">
              <div class="min-w-0">
                <span class="block text-[11px] font-semibold text-[var(--accent-strong)]">{{ inv.actorName || t('peerNewPlayerNumber', { number: idx + 1 }) }} · {{ t(`peerState_${peerSession.peerStates[inv.peerId] || 'waiting'}`) }}</span>
                <code class="block text-[11px] font-mono text-[var(--text-secondary)] truncate">{{ inv.inviteCode }}</code>
              </div>
              <DfButton size="xs" variant="outline" :title="t('copy')" :aria-label="t('copy')" @click="copyText(inv.inviteCode)"><Copy class="h-3 w-3" /></DfButton>
            </div>
          </div>
        </section>

        <PeerGuestTab
          v-else
          :entry-visible="entryVisible"
          :session-active="sessionActive"
          :joining="joining"
          :invite-input="guestCodeInput"
          :guest-stun-choice="guestStunChoice"
          :guest-custom-stun="guestCustomStun"
          :privacy-consent="privacyConsent"
          @update:invite-input="guestCodeInput = $event"
          @update:guest-stun-choice="guestStunChoice = $event"
          @update:guest-custom-stun="guestCustomStun = $event"
          @update:privacy-consent="privacyConsent = $event"
          @join="joinAsGuest"
        />
      </div>

      <aside class="df-glass-panel rounded-2xl p-5 space-y-3.5 text-xs">
        <div class="flex items-center gap-2 text-sm font-bold text-[var(--text-primary)]"><Shield class="h-4 w-4 text-[var(--accent-strong)] shrink-0" /><h3>{{ t('peerTrustPanelTitle') }}</h3></div>
        <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('peerTrustBody1') }}</p>
        <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('peerTrustBody2') }}</p>
        <div class="pt-2 border-t border-[var(--border-subtle)] flex items-center justify-between text-[11px] text-[var(--text-muted)]">
          <span>{{ t('peerConnectionStatus') }}</span>
          <strong class="font-mono text-[var(--accent-strong)]">{{ t(`peerState_${peerSession.state}`) }}</strong>
        </div>
      </aside>
    </div>

    <DfModal :open="showSoloConfirm" :title="t('peerConvertSoloTitle')" size="sm" @close="showSoloConfirm = false">
      <p class="text-xs text-[var(--text-secondary)] leading-relaxed">{{ t('peerConvertSoloContent') }}</p>
      <template #footer>
        <DfButton size="sm" variant="outline" @click="showSoloConfirm = false">{{ t('cancel') }}</DfButton>
        <DfButton size="sm" variant="primary" :loading="creating" @click="executeCreateHostRoom(true)">{{ t('peerConvertSoloAction') }}</DfButton>
      </template>
    </DfModal>
  </DfPageShell>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { Check, Copy, Link2, LogIn, PlugZap, RefreshCw, Shield, Unplug, Users } from 'lucide-vue-next'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { api, errorMessage } from '@/api/client'
import { copyToClipboard } from '@/lib/browser'
import { catalogApi, gamesApi } from '@/api/endpoints'
import type { GameSummary, RendezvousRoomResponse } from '@/api/types'
import {
  STUN_PRESETS,
  decodePeerInvite,
  encodePeerInvites,
  stunUrlsForPreset,
  type EncodedPeerInvite,
  type StunPresetId,
} from '@/peer/inviteCode'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()
const peerSession = usePeerSessionStore()

const activeTab = ref<'host' | 'guest'>('host')
const games = ref<GameSummary[]>([])
const selectedGameKey = ref('')
const peerCount = ref(3)
const stunPreset = ref<StunPresetId>('cloudflare')
const customStun = ref('')
const privacyConsent = ref(false)
const loading = ref(false)
const creating = ref(false)

// Host output
const invites = ref<EncodedPeerInvite[]>([])
const activeRoomCode = ref('')

// Guest input
const guestCodeInput = ref('')
const joining = ref(false)

const selectedGame = computed(() => games.value.find(g => g.game_key === selectedGameKey.value) || null)

const currentStepIndex = computed(() => {
  if (peerSession.state === 'connected') return 3
  if (peerSession.state !== 'idle' || invites.value.length > 0) return 2
  if (activeTab.value === 'guest' && decodedGuestInvite.value) return 2
  if (selectedGameKey.value && privacyConsent.value) return 1
  return 0
})

function stunPresetLabel(id: StunPresetId): string {
  if (id === 'cloudflare') return t('peerStunCloudflare')
  if (id === 'metered') return t('peerStunMetered')
  if (id === 'nextcloud') return t('peerStunNextcloud')
  if (id === 'multi') return t('peerStunMulti')
  if (id === 'none') return t('peerStunNone')
  return t('peerStunCustom')
}
const decodedGuestInvite = computed(() => {
  if (!guestCodeInput.value.trim()) return null
  try {
    return decodePeerInvite(guestCodeInput.value)
  } catch {
    return null
  }
})

async function load() {
  loading.value = true
  try {
    const [gRes] = await Promise.allSettled([gamesApi.list(), catalogApi.rendezvousConfig()])
    if (gRes.status === 'fulfilled') {
      games.value = gRes.value.games || []
      if (!selectedGameKey.value && games.value.length) selectedGameKey.value = games.value[0].game_key
    }
  } finally {
    loading.value = false
  }
}

async function createHostRoom() {
  if (!selectedGameKey.value) return
  if (!privacyConsent.value) {
    toast.error(t('peerPrivacyConsent'))
    return
  }
  creating.value = true
  try {
    const clampedCount = Math.max(1, Math.min(8, Math.trunc(Number(peerCount.value) || 3)))
    peerCount.value = clampedCount
    const stunUrls = stunUrlsForPreset(stunPreset.value, customStun.value)
    const raw = (await catalogApi.createRendezvousRoom(clampedCount)) as unknown as RendezvousRoomResponse
    activeRoomCode.value = raw.room_code || ''
    invites.value = raw.invitations?.length
      ? encodePeerInvites(raw, stunUrls, selectedGameKey.value)
      : []

    if (raw.host_peer_id && raw.host_token && raw.websocket_url) {
      peerSession.startMulti({
        isHost: true,
        localPeerId: raw.host_peer_id,
        token: raw.host_token,
        hostPeerId: raw.host_peer_id,
        guestPeerIds: (raw.invitations || []).map(i => i.peer_id),
        roomCode: raw.room_code,
        websocketUrl: raw.websocket_url,
        stunUrls,
        gameKey: selectedGameKey.value,
        localApi: (path: string, init?: RequestInit) => api(path, init),
      })
    }
    toast.success(t('peerCreateRoom'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    creating.value = false
  }
}

async function joinAsGuest() {
  if (!decodedGuestInvite.value) {
    toast.error(t('peerInvalidInvite'))
    return
  }
  if (!privacyConsent.value) {
    toast.error(t('peerPrivacyConsent'))
    return
  }
  joining.value = true
  try {
    const inv = decodedGuestInvite.value
    peerSession.startMulti({
      isHost: false,
      localPeerId: inv.peerId,
      token: inv.guestToken,
      hostPeerId: inv.hostPeerId,
      guestPeerIds: [inv.peerId],
      roomCode: inv.roomCode,
      websocketUrl: inv.websocketUrl,
      stunUrls: inv.stunUrls,
      gameKey: inv.gameKey,
      assignedActorId: inv.actorId,
    })
    toast.success(t('enterGame'))
    void router.push({ name: 'join', query: { game: inv.gameKey, peer: '1' } })
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    joining.value = false
  }
}

function disconnectPeer() {
  peerSession.reset()
  invites.value = []
  activeRoomCode.value = ''
  toast.info(t('peerDisconnect'))
}

async function copyText(text: string) {
  if (await copyToClipboard(text)) toast.success(t('copied'))
}

async function copyAllInvites() {
  const joined = invites.value.map((item, i) => `#${i + 1} (${item.peerId}): ${item.inviteCode}`).join('\n')
  if (joined) await copyText(joined)
}

onMounted(load)
</script>

<template>
  <DfPageShell eyebrow="PEER RENDEZVOUS" :title="t('peerConnectTitle')" :subtitle="t('peerConnectSubtitle')">
    <template #actions>
      <DfButton v-if="peerSession.state !== 'idle'" size="sm" variant="danger" @click="disconnectPeer">
        <Unplug class="h-4 w-4" /><span>{{ t('peerDisconnect') }}</span>
      </DfButton>
      <DfButton size="sm" :loading="loading" @click="load"><RefreshCw class="h-4 w-4" /><span>{{ t('refresh') }}</span></DfButton>
    </template>

    <!-- 4-Step Progress Strip -->
    <div class="grid grid-cols-2 sm:grid-cols-4 gap-2">
      <div
        v-for="(stepLabel, idx) in [t('peerStepSetup'), t('peerStepInvite'), t('peerStepConnect'), t('peerStepPlay')]"
        :key="idx"
        class="rounded-xl border px-3.5 py-2.5 text-xs font-medium transition-colors"
        :class="idx <= currentStepIndex
          ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/55 text-[var(--accent-strong)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]'"
      >
        {{ stepLabel }}
      </div>
    </div>

    <!-- Live Session Status Banner -->
    <section
      v-if="peerSession.state !== 'idle'"
      class="rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 px-5 py-4 flex flex-wrap items-center justify-between gap-3 text-xs"
    >
      <div class="flex items-center gap-2.5">
        <PlugZap class="h-4 w-4 text-[var(--accent-strong)]" />
        <div>
          <strong class="text-[var(--text-primary)]">{{ peerSession.isHost ? t('peerHostTab') : t('peerGuestTab') }} · {{ peerSession.roomCode || activeRoomCode }}</strong>
          <span class="block text-[11px] text-[var(--text-secondary)]">{{ t('peerStateLabel') }}: {{ peerSession.state }} · {{ t('peerGameLabel') }}: {{ peerSession.gameKey }}</span>
        </div>
      </div>
      <div class="flex gap-2">
        <DfButton size="xs" variant="primary" @click="router.push({ name: 'play', query: { game: peerSession.gameKey } })">
          <LogIn class="h-3.5 w-3.5" /><span>{{ t('enterGame') }}</span>
        </DfButton>
        <DfButton size="xs" variant="danger" @click="disconnectPeer">{{ t('peerDisconnect') }}</DfButton>
      </div>
    </section>

    <div class="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_320px] gap-6 items-start">
      <div class="space-y-4 min-w-0">
        <!-- Dual Tabs: Host / Guest -->
        <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1">
          <button type="button" class="h-8 px-4 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'host' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'host'">
            {{ t('peerHostTab') }}
          </button>
          <button type="button" class="h-8 px-4 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'guest' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'guest'">
            {{ t('peerGuestTab') }}
          </button>
        </div>

        <!-- HOST TAB -->
        <section v-if="activeTab === 'host'" class="df-glass-panel rounded-2xl p-6 space-y-5">
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div class="space-y-1.5">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('currentCampaign') }}</label>
              <DfSelect v-model="selectedGameKey" size="md">
                <option v-for="g in games" :key="g.game_key" :value="g.game_key">{{ g.world_name || g.game_key }}</option>
              </DfSelect>
              <p v-if="selectedGame && selectedGame.play_mode !== 'multiplayer'" class="text-[11px] text-[var(--text-muted)]">
                {{ t('peerSoloConvertHint') }}
              </p>
            </div>
            <div class="space-y-1.5">
              <label class="text-xs font-semibold text-[var(--text-secondary)] inline-flex items-center gap-1.5">
                <Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" /><span>{{ t('player') }} (1-8)</span>
              </label>
              <input v-model.number="peerCount" type="number" min="1" max="8" class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3.5 text-sm text-[var(--text-primary)] outline-none" />
            </div>
          </div>

          <!-- 6 STUN Presets + Custom -->
          <div class="space-y-2">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">STUN / ICE</label>
            <div class="flex flex-wrap gap-1.5">
              <button
                v-for="p in STUN_PRESETS"
                :key="p.id"
                type="button"
                class="h-7 px-3 rounded-lg border text-xs cursor-pointer"
                :class="stunPreset === p.id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
                @click="stunPreset = p.id"
              >
                {{ stunPresetLabel(p.id) }}
              </button>
            </div>
            <DfInput v-if="stunPreset === 'custom'" v-model="customStun" placeholder="stun:stun.example.com:3478" />
          </div>

          <!-- Privacy Consent -->
          <label class="flex items-start gap-2.5 text-xs text-[var(--text-secondary)] cursor-pointer select-none">
            <input v-model="privacyConsent" type="checkbox" class="mt-0.5 accent-[var(--accent)]" />
            <span>
              {{ t('peerPrivacyConsent') }}
              <RouterLink to="/legal/privacy" class="ml-1 text-[var(--accent-strong)] underline">{{ t('legalPrivacyTitle') }}</RouterLink>
            </span>
          </label>

          <div class="flex justify-end">
            <DfButton
              size="md"
              :variant="selectedGameKey && privacyConsent ? 'primary' : 'outline'"
              :loading="creating"
              :disabled="!selectedGameKey || !privacyConsent"
              @click="createHostRoom"
            >
              <Link2 class="h-4 w-4" /><span>{{ t('peerCreateRoom') }}</span>
            </DfButton>
          </div>

          <!-- Encoded DFP2 Invites List -->
          <div v-if="invites.length" class="space-y-3 pt-4 border-t border-[var(--border-subtle)]">
            <div class="flex items-center justify-between">
              <strong class="text-xs font-semibold text-[var(--accent-strong)]">{{ t('peerInviteCodes') }} ({{ invites.length }})</strong>
              <DfButton size="xs" variant="outline" @click="copyAllInvites"><Copy class="h-3.5 w-3.5" /><span>{{ t('copy') }}</span></DfButton>
            </div>
            <div v-for="(inv, idx) in invites" :key="inv.peerId" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 flex items-center justify-between gap-3">
              <div class="min-w-0">
                <span class="block text-[11px] font-mono text-[var(--accent-strong)]">{{ t('peerSeatLabel') }} #{{ idx + 1 }} · {{ inv.peerId }}</span>
                <code class="block text-[11px] font-mono text-[var(--text-secondary)] truncate">{{ inv.inviteCode }}</code>
              </div>
              <DfButton size="xs" variant="outline" @click="copyText(inv.inviteCode)"><Copy class="h-3 w-3" /></DfButton>
            </div>
          </div>
        </section>

        <!-- GUEST TAB -->
        <section v-else class="df-glass-panel rounded-2xl p-6 space-y-5">
          <div class="space-y-1.5">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('peerInviteCodes') }}</label>
            <textarea
              v-model="guestCodeInput"
              rows="4"
              placeholder="DFP2-eyJ..."
              class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
            />
          </div>

          <div v-if="decodedGuestInvite" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-3.5 text-xs space-y-1">
            <div class="inline-flex items-center gap-1.5 font-semibold text-[var(--accent-strong)]"><Check class="h-3.5 w-3.5" />{{ t('peerInviteValid') }}</div>
            <p class="text-[var(--text-secondary)]">{{ t('peerRoomLabel') }}: <strong class="font-mono">{{ decodedGuestInvite.roomCode }}</strong> · {{ t('peerGameLabel') }}: <strong class="font-mono">{{ decodedGuestInvite.gameKey }}</strong></p>
          </div>

          <label class="flex items-start gap-2.5 text-xs text-[var(--text-secondary)] cursor-pointer select-none">
            <input v-model="privacyConsent" type="checkbox" class="mt-0.5 accent-[var(--accent)]" />
            <span>
              {{ t('peerPrivacyConsent') }}
              <RouterLink to="/legal/privacy" class="ml-1 text-[var(--accent-strong)] underline">{{ t('legalPrivacyTitle') }}</RouterLink>
            </span>
          </label>

          <div class="flex justify-end">
            <DfButton
              size="md"
              :variant="decodedGuestInvite && privacyConsent ? 'primary' : 'outline'"
              :loading="joining"
              :disabled="!decodedGuestInvite || !privacyConsent"
              @click="joinAsGuest"
            >
              <Shield class="h-4 w-4" /><span>{{ t('enterGame') }}</span>
            </DfButton>
          </div>
        </section>
      </div>

      <!-- Right Security Boundary & Status Panel -->
      <aside class="df-glass-panel rounded-2xl p-5 space-y-3.5 text-xs">
        <div class="flex items-center gap-2 text-sm font-bold text-[var(--text-primary)]">
          <Shield class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
          <h3>{{ t('peerTrustPanelTitle') }}</h3>
        </div>
        <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('peerTrustBody1') }}</p>
        <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('peerTrustBody2') }}</p>
        <div class="pt-2 border-t border-[var(--border-subtle)] flex items-center justify-between text-[11px] text-[var(--text-muted)]">
          <span>{{ t('peerStateLabel') }}</span>
          <strong class="font-mono text-[var(--accent-strong)]">{{ peerSession.state }}</strong>
        </div>
      </aside>
    </div>
  </DfPageShell>
</template>

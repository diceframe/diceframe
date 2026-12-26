<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  AlertCircle,
  ClipboardPaste,
  Copy,
  ExternalLink,
  Link2,
  PlugZap,
  ShieldAlert,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { ApiError, errorMessage } from '@/api/client'
import { openGuestRelayFromInvite } from '@/features/peer/guestRelayApi'
import { classifyJoinInvitation, joinInvitationErrorKeys } from '@/features/peer/joinInvitation'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { peerErrorI18nKey } from '@/peer/errorText'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  open: boolean
  peerAvailable?: boolean
  /** When true, clicking P2P Connect / Host automatically navigates to /peer if caller does not intercept. */
  autoRoute?: boolean
  /** Optional pre-filled invite URL or code (e.g. from diceframe:// protocol handoff). */
  initialInput?: string
}>(), {
  peerAvailable: false,
  autoRoute: true,
  initialInput: '',
})

const emit = defineEmits<{
  close: []
  'update:open': [value: boolean]
  peer: [code: string]
  host: []
}>()

const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()
const peerSession = usePeerSessionStore()

const input = ref('')
const clipboardCandidate = ref('')
const joiningInApp = ref(false)
const inAppError = ref('')
const pendingSelfSignedOrigin = ref('')

// Manual zero-third-party pairing guest state (T02)
const manualBusy = ref(false)
const manualAnswerCode = ref('')
const manualGameKey = ref('')

const invitation = computed(() => classifyJoinInvitation(input.value))
const hasRecognizedInvite = computed(() =>
  invitation.value.kind === 'link'
  || invitation.value.kind === 'hubless'
  || invitation.value.kind === 'manual-offer'
  || invitation.value.kind === 'peer',
)

function clearInvitationInput() {
  input.value = ''
  inAppError.value = ''
  pendingSelfSignedOrigin.value = ''
  manualAnswerCode.value = ''
  manualGameKey.value = ''
}

async function inspectClipboard() {
  clipboardCandidate.value = ''
  if (input.value.trim() || typeof navigator === 'undefined' || !navigator.clipboard?.readText) return
  try {
    const clip = (await navigator.clipboard.readText()).trim()
    if (!clip) return
    const classified = classifyJoinInvitation(clip)
    if (
      classified.kind === 'link'
      || classified.kind === 'hubless'
      || classified.kind === 'manual-offer'
      || classified.kind === 'peer'
    ) {
      clipboardCandidate.value = clip
    }
  } catch {
    // Clipboard permission denied or unsupported — stay silent.
  }
}

watch(
  () => [props.open, props.initialInput] as const,
  ([isOpen, initial]) => {
    if (isOpen) {
      inAppError.value = ''
      pendingSelfSignedOrigin.value = ''
      manualAnswerCode.value = ''
      manualGameKey.value = ''
      if (initial?.trim()) {
        input.value = initial.trim()
      } else {
        void inspectClipboard()
      }
    } else {
      input.value = ''
      clipboardCandidate.value = ''
      inAppError.value = ''
      pendingSelfSignedOrigin.value = ''
      manualAnswerCode.value = ''
      manualGameKey.value = ''
    }
  },
)

watch(
  () => peerSession.connected,
  (isConnected) => {
    if (isConnected && manualGameKey.value && !peerSession.isHost) {
      const targetGame = manualGameKey.value
      manualGameKey.value = ''
      closeModal()
      void router.push({ name: 'join', query: { game: targetGame, peer: '1' } })
    }
  },
)

function closeModal() {
  emit('update:open', false)
  emit('close')
}

function applyClipboardCandidate() {
  if (!clipboardCandidate.value) return
  input.value = clipboardCandidate.value
  clipboardCandidate.value = ''
}

async function joinLinkInApp(trustSelfSigned = false) {
  if (invitation.value.kind !== 'link' || joiningInApp.value) return
  joiningInApp.value = true
  inAppError.value = ''
  if (!trustSelfSigned) pendingSelfSignedOrigin.value = ''
  try {
    const { session, seatToken } = await openGuestRelayFromInvite(invitation.value.url, {
      trustSelfSigned,
    })
    const query: Record<string, string> = { game: session.gameKey, share: '1' }
    if (seatToken) query.seat = seatToken
    closeModal()
    await router.push({ path: session.routePath, query })
  } catch (err) {
    if (err instanceof ApiError && err.code === 'guest_relay_tls_untrusted') {
      pendingSelfSignedOrigin.value = invitation.value.origin
      inAppError.value = t('guestRelayTlsUntrustedHint')
    } else {
      inAppError.value = errorMessage(err)
    }
  } finally {
    joiningInApp.value = false
  }
}

async function handleHublessConnect() {
  if (invitation.value.kind !== 'hubless') return
  inAppError.value = ''
  const { invite } = invitation.value
  try {
    await peerSession.joinHublessGuest(invite)
    closeModal()
    void router.push({ name: 'join', query: { game: invite.gameKey, peer: '1' } })
  } catch (err) {
    inAppError.value = formatJoinError(err)
  }
}

async function handleManualOfferAccept() {
  if (invitation.value.kind !== 'manual-offer' || manualBusy.value) return
  manualBusy.value = true
  inAppError.value = ''
  try {
    const { offer } = invitation.value
    manualGameKey.value = offer.gameKey
    manualAnswerCode.value = await peerSession.acceptManualGuestOffer(offer)
    toast.success(t('directConnectManualAnswerReady'))
  } catch (err) {
    inAppError.value = formatJoinError(err)
  } finally {
    manualBusy.value = false
  }
}

function formatJoinError(err: unknown): string {
  const raw = err instanceof Error ? err.message : errorMessage(err)
  const peerKey = peerErrorI18nKey(raw)
  if (peerKey) return t(peerKey)
  return errorMessage(err)
}

async function copyManualAnswer() {
  if (manualAnswerCode.value && await copyToClipboard(manualAnswerCode.value)) {
    toast.success(t('inviteCopied'))
  }
}

function handlePeerConnect() {
  if (invitation.value.kind !== 'peer') return
  const code = invitation.value.code
  emit('peer', code)
  closeModal()
  if (props.autoRoute) {
    void router.push({ name: 'peer', query: { mode: 'guest', invite: code } })
  }
}

function handleHostPeer() {
  emit('host')
  closeModal()
  if (props.autoRoute) {
    void router.push({ name: 'peer', query: { mode: 'host' } })
  }
}
</script>

<template>
  <DfModal
    :open="open"
    :title="t('friendJoinTitle')"
    :subtitle="t('friendJoinHint')"
    size="md"
    @close="closeModal"
    @update:open="emit('update:open', $event)"
  >
    <div class="space-y-4">
      <!-- Clipboard Auto-Detection Pill -->
      <div
        v-if="clipboardCandidate && !input.trim()"
        data-testid="friend-join-clipboard-banner"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs"
      >
        <div class="flex items-center gap-2 text-[var(--accent-strong)] min-w-0">
          <ClipboardPaste class="h-4 w-4 shrink-0" />
          <span class="truncate">{{ t('friendJoinClipboardDetected') }}</span>
        </div>
        <DfButton size="xs" variant="primary" @click="applyClipboardCandidate">
          {{ t('friendJoinClipboardFill') }}
        </DfButton>
      </div>

      <!-- Paste box is shown until a valid invitation is recognized, avoiding walls of raw encoded text -->
      <label v-if="!hasRecognizedInvite" class="block space-y-1.5">
        <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('friendJoinLabel') }}</span>
        <textarea
          v-model="input"
          data-testid="friend-join-input"
          rows="3"
          :placeholder="t('friendJoinPlaceholder')"
          :aria-invalid="invitation.kind === 'invalid'"
          autocomplete="off"
          autocapitalize="off"
          spellcheck="false"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)] break-all"
        />
      </label>

      <div
        v-if="invitation.kind === 'invalid'"
        class="rounded-xl border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)] px-3.5 py-2.5 text-xs text-[var(--danger)] flex items-center gap-2"
        role="alert"
      >
        <AlertCircle class="h-4 w-4 shrink-0" />
        <span>{{ t(joinInvitationErrorKeys[invitation.reason]) }}</span>
      </div>

      <!-- HTTP/HTTPS Invite Link: In-App Guest Mode (Primary) + Browser Fallback -->
      <div
        v-else-if="invitation.kind === 'link'"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/40 p-4 space-y-3"
        role="status"
      >
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--accent-strong)]">
            <Link2 class="h-4 w-4 shrink-0" />
            <span>{{ t('friendJoinLinkReady') }}</span>
          </div>
          <DfButton size="xs" variant="ghost" @click="clearInvitationInput">
            {{ t('directConnectChangeInvite') }}
          </DfButton>
        </div>
        <p class="font-mono text-xs text-[var(--text-secondary)] break-all">{{ invitation.origin }}</p>
        <p class="text-[11px] text-[var(--text-muted)]">{{ t('guestModeInAppBenefit') }}</p>

        <div
          v-if="pendingSelfSignedOrigin"
          class="rounded-lg border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] p-3 space-y-2 text-xs text-[var(--warning)]"
        >
          <div class="flex items-start gap-2">
            <ShieldAlert class="h-4 w-4 shrink-0 mt-0.5" />
            <span>{{ inAppError }}</span>
          </div>
          <DfButton size="xs" variant="primary" :loading="joiningInApp" @click="joinLinkInApp(true)">
            {{ t('guestRelayTrustSelfSignedBtn') }}
          </DfButton>
        </div>
        <div
          v-else-if="inAppError"
          class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]"
          role="alert"
        >
          {{ inAppError }}
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <DfButton
            data-testid="friend-join-in-app"
            size="sm"
            variant="primary"
            :loading="joiningInApp"
            @click="joinLinkInApp(false)"
          >
            <Link2 class="h-3.5 w-3.5" />
            <span>{{ t('friendJoinInAppBtn') }}</span>
          </DfButton>
          <a
            data-testid="friend-join-open-link"
            :href="invitation.url"
            target="_blank"
            rel="noopener noreferrer"
            class="inline-flex items-center justify-center gap-1.5 h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] text-xs font-medium hover:text-[var(--text-primary)] transition-all"
          >
            <ExternalLink class="h-3.5 w-3.5" />
            <span>{{ t('friendJoinOpenLink') }}</span>
          </a>
        </div>
      </div>

      <!-- New Hubless Direct Connect Invite (DFD1-...) — ZERO Hub dependency -->
      <div
        v-else-if="invitation.kind === 'hubless'"
        class="rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 p-4 space-y-3"
        role="status"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="inline-flex items-center gap-1.5 rounded-full bg-[var(--accent-soft)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--accent-strong)]">
            <PlugZap class="h-3.5 w-3.5 shrink-0" />
            <span>{{ t('directConnectHublessInviteReady') }}</span>
          </span>
          <DfButton size="xs" variant="ghost" @click="clearInvitationInput">
            {{ t('directConnectChangeInvite') }}
          </DfButton>
        </div>
        <div class="space-y-1">
          <p class="text-base font-bold text-[var(--text-primary)]">
            {{ invitation.invite.gameTitle || invitation.invite.gameKey }}
          </p>
          <p class="text-xs text-[var(--text-secondary)]">
            <template v-if="invitation.invite.actorId && invitation.invite.actorName">
              {{ t('directConnectJoinSeatExisting', { name: invitation.invite.actorName }) }}
            </template>
            <template v-else>
              {{ t('directConnectJoinSeatOpen') }}
            </template>
          </p>
        </div>
        <p class="text-[11px] text-[var(--text-muted)]">{{ t('directConnectGuestPrivacyNote') }}</p>
        <p v-if="inAppError" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]" role="alert">{{ inAppError }}</p>
        <DfButton data-testid="friend-join-hubless" size="md" variant="primary" class="w-full" @click="handleHublessConnect">
          <PlugZap class="h-3.5 w-3.5" /><span>{{ t('directConnectJoinRoomNow') }}</span>
        </DfButton>
      </div>

      <!-- Manual Zero-Third-Party Offer (DFM1-O-...) -->
      <div
        v-else-if="invitation.kind === 'manual-offer'"
        class="rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 p-4 space-y-3"
        role="status"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="inline-flex items-center gap-1.5 rounded-full bg-[var(--accent-soft)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--accent-strong)]">
            <PlugZap class="h-3.5 w-3.5 shrink-0" />
            <span>{{ t('directConnectManualOfferDetected') }}</span>
          </span>
          <DfButton size="xs" variant="ghost" @click="clearInvitationInput">
            {{ t('directConnectChangeInvite') }}
          </DfButton>
        </div>
        <div class="space-y-1">
          <p class="text-base font-bold text-[var(--text-primary)]">
            {{ invitation.offer.gameTitle || invitation.offer.gameKey }}
          </p>
          <p class="text-xs text-[var(--text-secondary)]">
            <template v-if="invitation.offer.actorId && invitation.offer.actorName">
              {{ t('directConnectJoinSeatExisting', { name: invitation.offer.actorName }) }}
            </template>
            <template v-else>
              {{ t('directConnectJoinSeatOpen') }}
            </template>
          </p>
        </div>
        <p v-if="inAppError" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]" role="alert">{{ inAppError }}</p>
        <template v-if="!manualAnswerCode">
          <DfButton
            data-testid="friend-join-manual-accept"
            size="md"
            variant="primary"
            class="w-full"
            :loading="manualBusy"
            @click="handleManualOfferAccept"
          >
            <PlugZap class="h-3.5 w-3.5" />
            <span>{{ t('directConnectManualAcceptBtn') }}</span>
          </DfButton>
        </template>
        <template v-else>
          <p class="text-xs text-[var(--text-secondary)] leading-relaxed">{{ t('directConnectManualSendBackHint') }}</p>
          <div class="flex items-center gap-2">
            <DfInput :model-value="manualAnswerCode" data-testid="friend-join-manual-answer-code" readonly size="sm" class="font-mono text-[11px] text-[var(--text-muted)]" />
            <DfButton size="sm" variant="primary" class="shrink-0" @click="copyManualAnswer">
              <Copy class="h-3.5 w-3.5" /><span>{{ t('directConnectCopyForHost') }}</span>
            </DfButton>
          </div>
        </template>
      </div>

      <!-- Legacy Hub Peer Code (DFP2-...) -->
      <div
        v-else-if="invitation.kind === 'peer'"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-4 space-y-2.5"
        role="status"
      >
        <div class="flex items-center gap-2 text-xs font-semibold text-[var(--accent-strong)]">
          <PlugZap class="h-4 w-4 shrink-0" />
          <span>{{ t('friendJoinPeerReady') }}</span>
        </div>
        <DfButton v-if="peerAvailable" data-testid="friend-join-peer" size="sm" variant="primary" @click="handlePeerConnect">
          <PlugZap class="h-3.5 w-3.5" /><span>{{ t('friendJoinConnect') }}</span>
        </DfButton>
        <p v-else class="text-xs text-[var(--text-muted)]">{{ t('friendJoinPeerUnavailable') }}</p>
      </div>

      <details v-if="peerAvailable" class="pt-3 border-t border-[var(--border-subtle)] text-xs">
        <summary class="cursor-pointer text-[var(--text-muted)] hover:text-[var(--text-primary)] select-none">
          {{ t('friendJoinMoreWays') }}
        </summary>
        <div class="mt-3">
          <DfButton data-testid="friend-join-host" size="sm" variant="outline" @click="handleHostPeer">
            <PlugZap class="h-3.5 w-3.5" /><span>{{ t('friendJoinHost') }}</span>
          </DfButton>
        </div>
      </details>
    </div>

    <template #footer>
      <DfButton size="sm" variant="outline" @click="closeModal">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>

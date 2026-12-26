<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { AlertTriangle, Copy, KeyRound, RefreshCw, ShieldCheck, Trash2 } from 'lucide-vue-next'
import DfQrCode from '@/components/common/DfQrCode.vue'
import DirectConnectPanel from '@/components/common/DirectConnectPanel.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTabs from '@/components/ui/DfTabs.vue'
import { ApiError, currentBackendUrl, errorMessage } from '@/api/client'
import { gamesApi, systemApi } from '@/api/endpoints'
import { roomPasswordProblem, roomPasswordProblemMessage } from '@/features/create/roomPassword'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { buildJoinLink, currentOrigin, isLoopbackUrl, normalizePublicBaseUrl, withHost } from '@/utils/shareLink'

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  title?: string
  hint?: string
  /** When set, issues / rotates a single-seat takeover link for this uid. */
  seatUid?: string
  /** Optional pre-issued seat token for a takeover link. */
  seatToken?: string
  hasRoomPassword?: boolean
  showRoomPasswordControls?: boolean
  soloMode?: boolean
}>(), {
  title: '',
  hint: '',
  seatUid: '',
  seatToken: '',
  hasRoomPassword: false,
  showRoomPasswordControls: true,
  soloMode: false,
})

const emit = defineEmits<{
  close: []
  'update:open': [value: boolean]
  'password-changed': [hasPassword: boolean]
  'mode-changed': [solo: boolean]
  'seat-token-issued': [payload: { uid: string; token: string }]
}>()

const router = useRouter()
const { t } = useAppLocale()
const settings = useSettingsStore()
const toast = useToastStore()

// Cache per-seat issued tokens across modal openings so unchanged tokens are reused safely.
const issuedSeatTokens = new Map<string, string>()

const hosts = ref<string[]>([])
const addressesLoading = ref(false)
const resolved = ref(false)
const selectedBase = ref('')

// Takeover seat token state
const activeSeatToken = ref('')
const seatIssuing = ref(false)
const seatError = ref('')
const needsRotateConfirm = ref(false)
const seatStaleNotice = ref(false)

// Room password state (NEVER trim room passwords!)
const localHasPassword = ref(props.hasRoomPassword)
const localSoloMode = ref(props.soloMode)
const modeSwitching = ref(false)
const roomPasswordInput = ref('')
const passwordBusy = ref(false)
const passwordError = ref('')

const frontendOrigin = computed(() => currentOrigin())
const configuredBase = computed(() => {
  const raw = String(settings.config.public_base_url || '').trim()
  return raw ? normalizePublicBaseUrl(raw) : ''
})

interface BaseOption {
  label: string
  value: string
  host?: string
}

const baseOptions = computed<BaseOption[]>(() => {
  const candidates: Array<{ value: string; host?: string }> = []
  if (configuredBase.value) candidates.push({ value: configuredBase.value })
  for (const host of hosts.value) {
    const url = withHost(frontendOrigin.value, host)
    if (url) candidates.push({ value: url, host })
  }
  if (frontendOrigin.value) candidates.push({ value: frontendOrigin.value })

  const options: BaseOption[] = []
  const seen = new Set<string>()
  for (const entry of candidates) {
    if (seen.has(entry.value)) continue
    seen.add(entry.value)
    options.push({ label: entry.value, value: entry.value, host: entry.host })
  }
  return options
})

const selectedHost = computed(() => baseOptions.value.find(o => o.value === selectedBase.value)?.host)

const effectiveSeatToken = computed(() => props.seatToken || activeSeatToken.value || undefined)

const link = computed(() => {
  if (!props.gameKey) return ''
  const backend = currentBackendUrl()
  const server = backend && selectedHost.value ? withHost(backend, selectedHost.value) : backend
  return buildJoinLink(
    props.gameKey,
    selectedBase.value || undefined,
    effectiveSeatToken.value,
    server || undefined,
  )
})

const localOnly = computed(() => resolved.value && Boolean(link.value) && isLoopbackUrl(link.value))
const canShareLink = computed(() =>
  resolved.value
  && !addressesLoading.value
  && !seatIssuing.value
  && !needsRotateConfirm.value
  && (!props.seatUid || Boolean(effectiveSeatToken.value)),
)

const activeTab = ref<'web' | 'direct'>('web')
const inviteTabs = computed(() => [
  { id: 'web', label: t('inviteTabWebLink') },
  { id: 'direct', label: t('inviteTabDirectConnect') },
])
const modalTitle = computed(() => props.title || (props.seatUid ? t('controlLink') : t('invitePlayer')))
const modalHint = computed(() => props.hint || (props.seatUid ? t('controlLinkQrHint') : t('inviteNewCharacterQrHint')))
const roomPasswordLiveProblem = computed(() => roomPasswordProblem(roomPasswordInput.value))
const roomPasswordLiveHint = computed(() => {
  if (!roomPasswordLiveProblem.value) return ''
  const [key, params] = roomPasswordProblemMessage(roomPasswordLiveProblem.value)
  return t(key, params)
})

function pickDefaultBase() {
  if (baseOptions.value.some(o => o.value === selectedBase.value)) return
  if (configuredBase.value) {
    selectedBase.value = configuredBase.value
    return
  }
  const lan = baseOptions.value.find(o => o.host && !isLoopbackUrl(o.value))
  selectedBase.value = (isLoopbackUrl(frontendOrigin.value) && lan?.value) || frontendOrigin.value
}

async function refreshAddresses() {
  addressesLoading.value = true
  try {
    const res = await systemApi.networkAddresses()
    const list = res.addresses || []
    hosts.value = list
      .map(entry => {
        if (entry.host) return entry.host
        try { return new URL(entry.url).hostname } catch { return '' }
      })
      .filter(Boolean)
  } catch {
    hosts.value = []
  } finally {
    addressesLoading.value = false
    pickDefaultBase()
    resolved.value = true
  }
}

async function requestSeatToken(rotate = false) {
  if (!props.gameKey || !props.seatUid) return
  const cacheKey = `${props.gameKey}\u0000${props.seatUid}`
  const cached = rotate ? '' : (issuedSeatTokens.get(cacheKey) || '')
  seatIssuing.value = true
  seatError.value = ''
  if (rotate) needsRotateConfirm.value = false
  try {
    const res = await gamesApi.createSeatToken(props.gameKey, props.seatUid, { rotate, check: cached || undefined })
    const tok = String(res.seat_token || res.token || '')
    if (!tok) throw new Error(res.error || t('requestFailed'))
    issuedSeatTokens.set(cacheKey, tok)
    activeSeatToken.value = tok
    seatStaleNotice.value = false
    needsRotateConfirm.value = false
    emit('seat-token-issued', { uid: props.seatUid, token: tok })
  } catch (err) {
    if (err instanceof ApiError && err.code === 'SEAT_TOKEN_EXISTS') {
      issuedSeatTokens.delete(cacheKey)
      seatStaleNotice.value = Boolean(cached)
      needsRotateConfirm.value = true
    } else {
      seatError.value = errorMessage(err)
    }
  } finally {
    seatIssuing.value = false
  }
}

async function switchToMultiplayer(silent = false): Promise<boolean> {
  if (!props.gameKey || !localSoloMode.value || modeSwitching.value) return true
  modeSwitching.value = true
  try {
    const res = await gamesApi.setMode(props.gameKey, false)
    if (res?.ok === false) throw new Error(res.error || t('requestFailed'))
    localSoloMode.value = false
    emit('mode-changed', false)
    if (!silent) toast.success(t('inviteSwitchedToMultiplayer'))
    return true
  } catch (err) {
    toast.error(errorMessage(err))
    return false
  } finally {
    modeSwitching.value = false
  }
}

async function copyLink() {
  if (!canShareLink.value || !link.value) return
  if (localSoloMode.value && props.showRoomPasswordControls) {
    const switched = await switchToMultiplayer(false)
    if (!switched) return
  }
  const targetLink = link.value
  if (await copyToClipboard(targetLink)) {
    toast.success(t('inviteCopied'))
  } else {
    toast.error(t('copyFailed'))
  }
}

async function submitRoomPassword(value: string) {
  if (passwordBusy.value || !props.gameKey) return
  passwordError.value = ''
  if (value !== '') {
    const problem = roomPasswordProblem(value)
    if (problem) {
      const [key, params] = roomPasswordProblemMessage(problem)
      passwordError.value = t(key, params)
      return
    }
  }
  passwordBusy.value = true
  try {
    const res = await gamesApi.setRoomPassword(props.gameKey, value)
    if (res?.ok === false) throw new Error(t('requestFailed'))
    localHasPassword.value = Boolean(value)
    roomPasswordInput.value = ''
    toast.success(value ? t('roomPasswordUpdated') : t('roomPasswordCleared'))
    emit('password-changed', localHasPassword.value)
  } catch (err) {
    passwordError.value = errorMessage(err)
  } finally {
    passwordBusy.value = false
  }
}

function openShareSettings() {
  emit('update:open', false)
  emit('close')
  void router.push('/settings')
}

function handleClose() {
  emit('update:open', false)
  emit('close')
}

watch(
  () => props.hasRoomPassword,
  (val) => { localHasPassword.value = Boolean(val) },
)
watch(
  () => props.soloMode,
  (val) => { localSoloMode.value = Boolean(val) },
)

watch(
  () => [props.open, props.gameKey, props.seatUid, props.seatToken] as const,
  async ([isOpen]) => {
    if (!isOpen) return
    activeTab.value = 'web'
    resolved.value = false
    activeSeatToken.value = props.seatToken || ''
    needsRotateConfirm.value = false
    seatStaleNotice.value = false
    seatError.value = ''
    passwordError.value = ''
    roomPasswordInput.value = ''
    localHasPassword.value = Boolean(props.hasRoomPassword)
    localSoloMode.value = Boolean(props.soloMode)

    if (!settings.loaded && !settings.loading) {
      await settings.load().catch(() => undefined)
    }
    await Promise.all([
      refreshAddresses(),
      props.seatUid && !props.seatToken ? requestSeatToken(false) : Promise.resolve(),
    ])
  },
  { immediate: true },
)
</script>

<template>
  <DfModal :open="open" :title="modalTitle" :subtitle="modalHint" size="md" @close="handleClose" @update:open="emit('update:open', $event)">
    <div class="space-y-4">
      <DfTabs v-model="activeTab" :items="inviteTabs" />

      <!-- Solo -> Multiplayer Auto-Switch Notice -->
      <div
        v-if="localSoloMode && showRoomPasswordControls"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/55 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs"
        data-testid="invite-solo-banner"
      >
        <span class="text-[var(--text-primary)]">{{ t('inviteSoloModeNotice') }}</span>
        <DfButton size="xs" variant="primary" :loading="modeSwitching" @click="switchToMultiplayer(false)">
          {{ t('inviteSwitchMultiplayerBtn') }}
        </DfButton>
      </div>

      <!-- Hubless Direct Connect + Manual Pairing Tab -->
      <DirectConnectPanel
        v-if="activeTab === 'direct'"
        :game-key="gameKey"
        :solo-mode="localSoloMode"
        :seat-uid="seatUid"
        @mode-changed="localSoloMode = $event; emit('mode-changed', $event)"
      />

      <!-- Web Link / LAN / Tunnel Tab -->
      <template v-else>

        <!-- SEAT_TOKEN_EXISTS Rotation Confirmation -->
        <div
          v-if="needsRotateConfirm"
          class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] p-4 space-y-3 text-xs"
          data-testid="seat-rotate-confirm"
        >
          <div class="flex items-start gap-2 text-[var(--warning)] font-semibold">
            <AlertTriangle class="h-4 w-4 shrink-0 mt-0.5" />
            <div class="space-y-1">
              <strong>{{ t('seatLinkReissueTitle') }}</strong>
              <p v-if="seatStaleNotice" class="font-normal">{{ t('seatLinkStale') }}</p>
              <p class="font-normal text-[var(--text-secondary)]">{{ t('seatLinkReissueContent') }}</p>
            </div>
          </div>
          <div class="flex justify-end gap-2">
            <DfButton size="xs" variant="outline" @click="handleClose">{{ t('cancel') }}</DfButton>
            <DfButton size="xs" variant="danger" :loading="seatIssuing" @click="requestSeatToken(true)">
              {{ t('seatLinkReissueConfirm') }}
            </DfButton>
          </div>
        </div>

        <p v-if="seatError" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]">{{ seatError }}</p>

        <template v-if="!needsRotateConfirm">
          <!-- Reachable Address Selector -->
          <div class="space-y-1.5">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('inviteAddressLabel') }}</label>
            <div class="flex gap-2">
              <DfSelect v-model="selectedBase" size="sm" class="flex-1" :disabled="addressesLoading">
                <option v-for="opt in baseOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
              </DfSelect>
              <DfButton size="sm" variant="outline" :loading="addressesLoading" :title="t('refresh')" :aria-label="t('refresh')" @click="refreshAddresses">
                <RefreshCw class="h-3.5 w-3.5" />
              </DfButton>
            </div>
            <p class="text-[11.5px] text-[var(--text-muted)] leading-relaxed">
              {{ t('inviteAddressHint') }}
              <button type="button" class="ml-1 text-[var(--accent-strong)] underline cursor-pointer" @click="openShareSettings">
                {{ t('inviteAddressSettingsLink') }}
              </button>
            </p>
            <p v-if="localOnly" class="rounded-lg border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)] flex items-center gap-2">
              <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
              <span>{{ t('inviteLocalOnlyWarning') }}</span>
            </p>
          </div>

          <!-- QR Code + Copyable Link -->
          <div class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-4 flex flex-col items-center gap-3">
            <p v-if="!canShareLink" class="py-10 text-xs text-[var(--text-muted)]">{{ t('inviteAddressResolving') }}</p>
            <template v-else>
              <DfQrCode :value="link" :size="184" />
              <p class="text-xs text-[var(--text-muted)] text-center">{{ t('inviteScanHint') }}</p>
              <code class="w-full block rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 font-mono text-[11.5px] text-[var(--text-primary)] break-all select-all">
                {{ link }}
              </code>
            </template>
          </div>
        </template>

        <!-- Room Password Management (Optional, when not single-seat takeover) -->
        <div
          v-if="showRoomPasswordControls && !seatUid"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-4 space-y-3"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
              <ShieldCheck class="h-4 w-4 text-[var(--accent-strong)]" />
              <span>{{ t('roomPassword') }}</span>
            </span>
            <span
              class="px-2 py-0.5 rounded-full text-[11px] font-medium"
              :class="localHasPassword ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'bg-[var(--bg-surface-1)] text-[var(--text-muted)]'"
            >
              {{ localHasPassword ? t('roomPasswordConfigured') : t('roomPasswordUnconfigured') }}
            </span>
          </div>
          <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('roomPasswordDialogHint') }}</p>
          <div class="flex flex-col sm:flex-row gap-2">
            <DfInput
              v-model="roomPasswordInput"
              type="password"
              autocomplete="new-password"
              :placeholder="t('roomPasswordNewPlaceholder')"
              :disabled="passwordBusy"
              class="flex-1"
            />
            <DfButton
              size="sm"
              variant="primary"
              :loading="passwordBusy"
              :disabled="!roomPasswordInput || Boolean(roomPasswordLiveProblem)"
              @click="submitRoomPassword(roomPasswordInput)"
            >
              <KeyRound class="h-3.5 w-3.5" /><span>{{ t('roomPasswordSave') }}</span>
            </DfButton>
            <DfButton
              v-if="localHasPassword"
              size="sm"
              variant="danger"
              :loading="passwordBusy"
              @click="submitRoomPassword('')"
            >
              <Trash2 class="h-3.5 w-3.5" /><span>{{ t('roomPasswordRemove') }}</span>
            </DfButton>
          </div>
          <p v-if="roomPasswordLiveHint" class="text-[11.5px] text-[var(--warning)]">{{ roomPasswordLiveHint }}</p>
          <p v-if="passwordError" class="text-xs text-[var(--danger)]">{{ passwordError }}</p>
        </div>
      </template>
    </div>

    <template #footer>
      <DfButton size="sm" variant="outline" @click="handleClose">{{ t('close') }}</DfButton>
      <DfButton v-if="activeTab === 'web'" size="sm" variant="primary" :disabled="!canShareLink" @click="copyLink">
        <Copy class="h-3.5 w-3.5" /><span>{{ t('inviteCopyLink') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>

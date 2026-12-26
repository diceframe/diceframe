<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  QrCode,
  RefreshCw,
  Smartphone,
  Trash2,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfQrCode from '@/components/common/DfQrCode.vue'
import { systemApi } from '@/api/endpoints'
import type { PairedDeviceEntry } from '@/api/modules/system'
import { currentBackendUrl, errorMessage } from '@/api/client'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { buildPairingPayload, isLoopbackUrl, normalizePublicBaseUrl } from '@/utils/shareLink'

const props = withDefaults(defineProps<{
  publicBaseUrl?: string
  autoIssue?: boolean
}>(), {
  publicBaseUrl: '',
  autoIssue: false,
})

const { t } = useAppLocale()
const toast = useToastStore()

const reachableUrls = ref<string[]>([])
const addressesLoading = ref(false)
const selectedAddress = ref('')
const code = ref('')
const codeIssuing = ref(false)
const secondsLeft = ref(0)
const copiedCode = ref(false)
const devices = ref<PairedDeviceEntry[]>([])
const devicesLoading = ref(false)
const devicesOpen = ref(false)

let countdownTimer: ReturnType<typeof setInterval> | undefined
let copiedResetTimer: ReturnType<typeof setTimeout> | undefined

const publicUrl = computed(() =>
  props.publicBaseUrl ? normalizePublicBaseUrl(props.publicBaseUrl) : '',
)

const addresses = computed(() => [
  ...new Set([...(publicUrl.value ? [publicUrl.value] : []), ...reachableUrls.value]),
])

const payload = computed(() =>
  code.value && selectedAddress.value ? buildPairingPayload(selectedAddress.value, code.value) : '',
)

const loopbackWarning = computed(() => Boolean(selectedAddress.value && isLoopbackUrl(selectedAddress.value)))

function stopCountdown() {
  if (countdownTimer !== undefined) {
    clearInterval(countdownTimer)
    countdownTimer = undefined
  }
}

function expireCode() {
  stopCountdown()
  code.value = ''
  secondsLeft.value = 0
}

function onAddressChange() {
  expireCode()
}

async function loadAddresses() {
  addressesLoading.value = true
  try {
    const res = await systemApi.networkAddresses()
    const list = (res.addresses || []).map(item => item.url).filter(Boolean)
    reachableUrls.value = list
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    addressesLoading.value = false
  }
  if (!addresses.value.includes(selectedAddress.value)) {
    selectedAddress.value = addresses.value[0] || normalizePublicBaseUrl(currentBackendUrl())
  }
}

async function loadDevices() {
  devicesLoading.value = true
  try {
    const res = await systemApi.devices()
    devices.value = res.devices || []
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    devicesLoading.value = false
  }
}

async function issueCode() {
  if (!selectedAddress.value) await loadAddresses()
  if (!selectedAddress.value) return
  codeIssuing.value = true
  try {
    const res = await systemApi.createPairing()
    const nextCode = String(res.code || '').trim()
    if (!nextCode) return
    code.value = nextCode
    const ttl = typeof res.expires_in === 'number' && Number.isFinite(res.expires_in) ? res.expires_in : 120
    secondsLeft.value = Math.max(1, Math.round(ttl))
    stopCountdown()
    countdownTimer = setInterval(() => {
      secondsLeft.value -= 1
      if (secondsLeft.value <= 0) expireCode()
    }, 1000)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    codeIssuing.value = false
  }
}

async function copyShortCode() {
  if (!code.value) return
  const ok = await copyToClipboard(code.value)
  if (!ok) {
    toast.error(t('copyFailed'))
    return
  }
  copiedCode.value = true
  toast.success(t('copied'))
  if (copiedResetTimer !== undefined) clearTimeout(copiedResetTimer)
  copiedResetTimer = setTimeout(() => { copiedCode.value = false }, 1800)
}

async function revokeDevice(device: PairedDeviceEntry) {
  const label = device.label || t('pairingUnnamedDevice')
  const ok = await toast.confirm({
    title: t('pairingRevoke'),
    content: t('pairingRevokeConfirm', { name: label }),
    danger: true,
  })
  if (!ok) return
  try {
    await systemApi.revokeDevice(device.id)
    toast.success(t('pairingRevoked', { name: label }))
    await loadDevices()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function revokeAll() {
  const ok = await toast.confirm({
    title: t('pairingRevokeAll'),
    content: t('pairingRevokeAllConfirm'),
    danger: true,
  })
  if (!ok) return
  try {
    const res = await systemApi.revokeAllDevices()
    toast.success(t('pairingRevokedAll', { count: res.revoked ?? devices.value.length }))
    await loadDevices()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

function formatTime(value?: string): string {
  if (!value) return t('pairingNeverSeen')
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString()
}

async function initialize() {
  await Promise.all([loadAddresses(), loadDevices()])
  if (props.autoIssue && !code.value && selectedAddress.value) {
    await issueCode()
  }
}

onBeforeUnmount(() => {
  stopCountdown()
  if (copiedResetTimer !== undefined) clearTimeout(copiedResetTimer)
})

defineExpose({ initialize, issueCode, expireCode })
</script>

<template>
  <section class="space-y-4">
    <p class="text-xs text-[var(--text-muted)] leading-relaxed">{{ t('pairingHelp') }}</p>

    <!-- Reachable Server Address Picker -->
    <div class="space-y-1.5">
      <div class="flex items-center justify-between gap-2">
        <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('pairingAddressLabel') }}</label>
        <DfButton
          size="xs"
          variant="ghost"
          :loading="addressesLoading"
          :title="t('pairingAddressRefresh')"
          @click="initialize"
        >
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
      </div>
      <DfSelect v-model="selectedAddress" size="sm" @update:model-value="onAddressChange">
        <option v-if="!addresses.length" value="" disabled>{{ t('pairingAddressPlaceholder') }}</option>
        <option v-for="url in addresses" :key="url" :value="url">{{ url }}</option>
      </DfSelect>
      <p class="text-[11px] text-[var(--text-muted)]">{{ t('pairingAddressHint') }}</p>
      <p
        v-if="loopbackWarning"
        class="rounded-lg border border-[color-mix(in_srgb,var(--warning)_40%,transparent)] bg-[var(--warning-soft)] px-2.5 py-1.5 text-[11px] text-[var(--warning)] inline-flex items-start gap-1.5 w-full"
      >
        <AlertTriangle class="h-3.5 w-3.5 shrink-0 mt-0.5" />
        <span>{{ t('inviteLocalOnlyWarning') }}</span>
      </p>
    </div>

    <!-- QR Stage & Short Code -->
    <div class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-4 flex flex-col items-center gap-3">
      <template v-if="payload">
        <span class="px-2.5 py-0.5 rounded-full border border-[color-mix(in_srgb,var(--warning)_40%,transparent)] bg-[var(--warning-soft)] text-[11px] font-semibold text-[var(--warning)] tabular-nums">
          {{ t('pairingExpiresIn', { seconds: secondsLeft }) }}
        </span>
        <div class="p-3 rounded-2xl bg-white shadow-lg">
          <DfQrCode :value="payload" :size="196" />
        </div>
        <div class="flex items-center gap-2">
          <code class="px-3 py-1 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent-border)] font-mono text-base font-bold tracking-[0.18em] text-[var(--accent-strong)] select-all">
            {{ code }}
          </code>
          <DfButton size="xs" variant="outline" :title="t('pairingCopyCode')" @click="copyShortCode">
            <Check v-if="copiedCode" class="h-3.5 w-3.5 text-[var(--success)]" />
            <Copy v-else class="h-3.5 w-3.5" />
            <span>{{ copiedCode ? t('copied') : t('pairingCopyCode') }}</span>
          </DfButton>
        </div>
        <p class="text-[11.5px] text-[var(--text-muted)] text-center max-w-[320px] leading-relaxed">
          {{ t('pairingScanHint') }}
        </p>
      </template>

      <div v-else class="py-6 flex flex-col items-center gap-2 text-[var(--text-muted)]">
        <QrCode class="h-10 w-10 opacity-60" />
        <p class="text-xs text-center">{{ t('pairingIdleHint') }}</p>
      </div>

      <DfButton
        variant="primary"
        size="sm"
        class="w-full"
        :loading="codeIssuing"
        :disabled="!selectedAddress"
        @click="issueCode"
      >
        <QrCode class="h-4 w-4" />
        <span>{{ code ? t('pairingRegenerate') : t('pairingGenerate') }}</span>
      </DfButton>
    </div>

    <!-- Collapsible Paired Devices List & Revoke -->
    <div class="border-t border-[var(--border-subtle)] pt-3 space-y-2.5">
      <button
        type="button"
        class="w-full h-10 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)] flex items-center gap-2 text-xs font-semibold text-[var(--text-secondary)] cursor-pointer transition-colors"
        :aria-expanded="devicesOpen"
        @click="devicesOpen = !devicesOpen"
      >
        <Smartphone class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
        <span>{{ t('pairingDevicesTitle') }}</span>
        <span class="px-1.5 py-0.5 rounded-full bg-[var(--accent-soft)] text-[11px] text-[var(--accent-strong)] tabular-nums">
          {{ devices.length }}
        </span>
        <ChevronDown v-if="devicesOpen" class="h-4 w-4 ml-auto text-[var(--text-muted)]" />
        <ChevronRight v-else class="h-4 w-4 ml-auto text-[var(--text-muted)]" />
      </button>

      <div v-if="devicesOpen" class="space-y-2">
        <div v-if="devices.length" class="flex justify-end">
          <DfButton size="xs" variant="danger" @click="revokeAll">
            <Trash2 class="h-3.5 w-3.5" />
            <span>{{ t('pairingRevokeAll') }}</span>
          </DfButton>
        </div>

        <p v-if="devicesLoading" class="py-3 text-center text-xs text-[var(--text-muted)]">
          {{ t('loading') }}…
        </p>

        <div v-else-if="devices.length" class="space-y-1.5 max-h-52 overflow-y-auto">
          <div
            v-for="device in devices"
            :key="device.id"
            class="flex items-center gap-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 px-3 py-2"
          >
            <Smartphone class="h-4 w-4 text-[var(--text-muted)] shrink-0" />
            <div class="flex-1 min-w-0">
              <div class="text-xs font-semibold text-[var(--text-primary)] truncate">
                {{ device.label || t('pairingUnnamedDevice') }}
              </div>
              <div class="text-[11px] text-[var(--text-muted)] truncate">
                {{ t('pairingLastSeen', { at: formatTime(device.last_seen_at) }) }}
              </div>
            </div>
            <DfButton size="xs" variant="ghost" class="text-[var(--danger)] hover:bg-[var(--danger-soft)]" @click="revokeDevice(device)">
              <Trash2 class="h-3.5 w-3.5" />
              <span>{{ t('pairingRevoke') }}</span>
            </DfButton>
          </div>
        </div>

        <p v-else class="py-3 text-center text-xs text-[var(--text-muted)]">
          {{ t('pairingNoDevices') }}
        </p>
      </div>
    </div>
  </section>
</template>

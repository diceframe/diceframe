<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertTriangle, CheckCircle2, Copy, Lock, RefreshCw, ShieldCheck } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { systemApi, type SecurityPrepareResponse, type SecurityTransportStatus } from '@/api/modules/system'
import { errorMessage } from '@/api/client'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const { t } = useAppLocale()
const toast = useToastStore()

const status = ref<SecurityTransportStatus | null>(null)
const busy = ref<'load' | 'enable' | 'disable' | 'regenerate' | 'acme' | 'activate' | 'restart' | ''>('')
const acmeIdentifierType = ref<'dns' | 'ip'>('dns')
const acmeIdentifier = ref('')
const acmeContactEmail = ref('')
const acmeChallengePort = ref(80)
const pendingPrepare = ref<SecurityPrepareResponse | null>(null)
const restartPrompt = ref('')
const switchingOrigin = ref('')
let pollCancelled = false

const currentOrigin = typeof window !== 'undefined' ? window.location.origin : ''
const isHttpsActive = computed(() => status.value?.scheme === 'https' || status.value?.tls_mode === 'self_signed' || status.value?.tls_mode === 'lets_encrypt')
const cert = computed(() => status.value?.certificate || null)
const certSanText = computed(() => (cert.value?.san || []).join(', '))

async function loadStatus() {
  busy.value = 'load'
  try {
    const res = await systemApi.securityStatus()
    status.value = res
    if (res.acme) {
      acmeIdentifierType.value = res.acme.identifier_type === 'ip' ? 'ip' : 'dns'
      acmeIdentifier.value = res.acme.identifier || ''
      acmeContactEmail.value = res.acme.contact_email || ''
      acmeChallengePort.value = Number(res.acme.http_challenge_port || 80)
    }
  } catch {
    status.value = null
  } finally {
    if (busy.value === 'load') busy.value = ''
  }
}

async function copyFingerprint() {
  const fp = cert.value?.fingerprint_sha256 || ''
  if (!fp) return
  if (await copyToClipboard(fp)) toast.success(t('securityFingerprintCopied'))
}

async function copyCurrentOrigin() {
  if (!currentOrigin) return
  if (await copyToClipboard(currentOrigin)) toast.success(t('securityAddressCopied'))
}

async function waitAndNavigateToOrigin(targetOrigin: string): Promise<void> {
  switchingOrigin.value = targetOrigin
  const deadline = Date.now() + 30_000
  while (!pollCancelled && Date.now() < deadline) {
    await new Promise(resolve => window.setTimeout(resolve, 1000))
    if (pollCancelled) return
    try {
      await systemApi.probeOriginHealth(targetOrigin)
      break
    } catch {
      // Expected while server restarts onto the new scheme.
    }
  }
  if (!pollCancelled && typeof window !== 'undefined') {
    window.location.assign(targetOrigin)
  }
}

async function prepareSelfSigned() {
  if (busy.value) return
  busy.value = 'enable'
  try {
    const prepared = await systemApi.securityPrepare('self_signed')
    if (!prepared.ok || !prepared.token || !prepared.certificate) {
      toast.error(prepared.error || t('securityPrepareFailed'))
      return
    }
    pendingPrepare.value = prepared
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = ''
  }
}

async function prepareLetsEncrypt() {
  if (busy.value) return
  const identifier = acmeIdentifier.value.trim()
  if (!identifier) {
    toast.error(t('securityAcmeIdentifierRequired'))
    return
  }
  busy.value = 'acme'
  try {
    const prepared = await systemApi.securityPrepare('lets_encrypt', {
      identifier_type: acmeIdentifierType.value,
      identifier,
      contact_email: acmeContactEmail.value.trim(),
      challenge_type: 'http-01',
      http_challenge_port: Number(acmeChallengePort.value) || 80,
    })
    if (!prepared.ok || !prepared.token || !prepared.certificate) {
      toast.error(prepared.error || t('securityAcmePrepareFailed'))
      return
    }
    pendingPrepare.value = prepared
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = ''
  }
}

async function confirmActivatePrepared() {
  const prepared = pendingPrepare.value
  if (!prepared?.token || busy.value) return
  busy.value = 'activate'
  try {
    const activated = await systemApi.securityActivate(prepared.token)
    if (!activated.ok || !activated.target_origin) {
      toast.error(activated.error || t('securityActivateFailed'))
      return
    }
    pendingPrepare.value = null
    toast.info(t('securitySwitchingOrigin', { origin: activated.target_origin }))
    await waitAndNavigateToOrigin(activated.target_origin)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = ''
  }
}

async function disableHttps() {
  if (busy.value) return
  const ok = await toast.confirm({
    title: t('securityDisableHttps'),
    content: t('securityDisableConfirm'),
    confirmText: t('securityDisableConfirmAction'),
    danger: true,
  })
  if (!ok) return
  busy.value = 'disable'
  try {
    const res = await systemApi.securityDisable()
    if (!res.ok || !res.target_origin) {
      toast.error(res.error || t('securityDisableFailed'))
      return
    }
    toast.info(t('securitySwitchingOrigin', { origin: res.target_origin }))
    await waitAndNavigateToOrigin(res.target_origin)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = ''
  }
}

async function regenerateCert() {
  if (busy.value) return
  const ok = await toast.confirm({
    title: t('securityRegenerateCertificate'),
    content: t('securityRegenerateConfirm'),
    confirmText: t('securityRegenerateConfirmAction'),
    danger: true,
  })
  if (!ok) return
  busy.value = 'regenerate'
  try {
    const res = await systemApi.regenerateSelfSigned()
    if (!res.ok) {
      toast.error(res.error || t('securityRegenerateFailed'))
      return
    }
    toast.success(t('securityRegenerateDone'))
    await loadStatus()
    if (res.restart_required) {
      restartPrompt.value = t('securityRegenerateRestartHint')
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = ''
  }
}

async function triggerRestart() {
  if (busy.value) return
  busy.value = 'restart'
  try {
    await systemApi.restart()
    toast.info(t('securitySwitchingOrigin', { origin: currentOrigin }))
    await waitAndNavigateToOrigin(currentOrigin)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = ''
  }
}

onMounted(() => { void loadStatus() })
onBeforeUnmount(() => { pollCancelled = true })
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
    <header class="px-4 py-3 flex flex-wrap items-center justify-between gap-2">
      <div class="min-w-0">
        <h3 class="text-sm font-semibold inline-flex items-center gap-2 text-[var(--text-primary)]">
          <Lock class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('securityConnectionTitle') }}</span>
        </h3>
        <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('securityConnectionHint') }}</p>
      </div>
      <div class="flex items-center gap-2">
        <span
          class="px-2.5 py-0.5 rounded-full text-xs font-medium"
          :class="isHttpsActive
            ? 'bg-[var(--success-soft)] text-[var(--success)]'
            : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
        >
          {{ status?.scheme ? status.scheme.toUpperCase() : (isHttpsActive ? 'HTTPS' : 'HTTP') }}
          · {{ status?.tls_mode === 'lets_encrypt' ? t('securityModeLetsEncrypt') : status?.tls_mode === 'self_signed' ? t('securityModeSelfSigned') : t('securityModeHttp') }}
        </span>
        <DfButton size="xs" variant="ghost" :loading="busy === 'load'" :title="t('refresh')" :aria-label="t('refresh')" @click="loadStatus">
          <RefreshCw class="h-3.5 w-3.5" />
        </DfButton>
      </div>
    </header>

    <div v-if="status?.degraded_error" class="px-4 py-3 bg-[var(--danger-soft)] text-xs text-[var(--danger)] flex items-center gap-2">
      <AlertTriangle class="h-4 w-4 shrink-0" />
      <span>{{ status.degraded_error }}</span>
    </div>

    <div v-if="restartPrompt || switchingOrigin" class="px-4 py-3 bg-[var(--warning-soft)] text-xs text-[var(--warning)] flex flex-wrap items-center justify-between gap-2">
      <span>{{ switchingOrigin ? t('securitySwitchingOrigin', { origin: switchingOrigin }) : restartPrompt }}</span>
      <DfButton v-if="restartPrompt && !switchingOrigin" size="xs" variant="primary" :loading="busy === 'restart'" @click="triggerRestart">
        {{ t('restart') }}
      </DfButton>
    </div>

    <!-- Mode rows -->
    <div class="p-4 space-y-3">
      <!-- HTTP only -->
      <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 flex flex-wrap items-center justify-between gap-3">
        <div class="min-w-0">
          <strong class="block text-xs font-semibold text-[var(--text-primary)]">{{ t('securityModeHttp') }}</strong>
          <small class="text-[11px] text-[var(--text-muted)]">{{ t('securityModeHttpHint') }}</small>
        </div>
        <span v-if="!status || status.tls_mode === 'off'" class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[var(--success-soft)] text-[var(--success)] text-xs font-medium">
          <CheckCircle2 class="h-3.5 w-3.5" />
          {{ t('securityModeActive') }}
        </span>
        <DfButton v-else size="xs" variant="outline" :loading="busy === 'disable'" :disabled="busy !== ''" @click="disableHttps">
          {{ t('securitySwitchToHttp') }}
        </DfButton>
      </div>

      <!-- Self-signed HTTPS -->
      <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 flex flex-wrap items-center justify-between gap-3">
        <div class="min-w-0">
          <strong class="block text-xs font-semibold text-[var(--text-primary)]">{{ t('securityModeSelfSigned') }}</strong>
          <small class="text-[11px] text-[var(--text-muted)]">{{ t('securityModeSelfSignedHint') }}</small>
        </div>
        <div class="flex items-center gap-2">
          <span v-if="status?.tls_mode === 'self_signed'" class="px-2 py-0.5 rounded-full bg-[var(--warning-soft)] text-[var(--warning)] text-[11px]">
            {{ t('securityInsecureIndicator') }}
          </span>
          <span v-if="status?.tls_mode === 'self_signed'" class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[var(--success-soft)] text-[var(--success)] text-xs font-medium">
            <CheckCircle2 class="h-3.5 w-3.5" />
            {{ t('securityModeActive') }}
          </span>
          <DfButton v-else size="xs" variant="primary" :loading="busy === 'enable'" :disabled="busy !== ''" @click="prepareSelfSigned">
            {{ status?.tls_mode === 'lets_encrypt' ? t('securitySwitchToLocalHttps') : t('securityEnableLocalHttps') }}
          </DfButton>
        </div>
      </div>

      <!-- Let's Encrypt / ACME -->
      <details class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3" :open="status?.tls_mode === 'lets_encrypt'">
        <summary class="flex flex-wrap items-center justify-between gap-2 cursor-pointer select-none">
          <div>
            <strong class="block text-xs font-semibold text-[var(--text-primary)]">{{ t('securityModeLetsEncrypt') }}</strong>
            <small class="text-[11px] text-[var(--text-muted)]">{{ t('securityModeLetsEncryptHint') }}</small>
          </div>
          <span v-if="status?.tls_mode === 'lets_encrypt'" class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[var(--success-soft)] text-[var(--success)] text-xs font-medium">
            <CheckCircle2 class="h-3.5 w-3.5" />
            {{ t('securityModeActive') }}
          </span>
        </summary>
        <div class="mt-3 pt-3 border-t border-[var(--border-subtle)] space-y-3">
          <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
            <div class="space-y-1">
              <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('securityAcmeStepType') }}</label>
              <DfSelect v-model="acmeIdentifierType" size="sm">
                <option value="dns">{{ t('securityAcmeDomain') }}</option>
                <option value="ip">{{ t('securityAcmePublicIp') }}</option>
              </DfSelect>
            </div>
            <div class="space-y-1">
              <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('securityAcmeStepAddress') }}</label>
              <DfInput v-model="acmeIdentifier" :placeholder="acmeIdentifierType === 'dns' ? 'game.example.com' : t('securityAcmeIpPlaceholder')" />
            </div>
            <div class="space-y-1">
              <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('securityAcmeStepVerify') }}</label>
              <DfInput
                type="number"
                :model-value="acmeChallengePort"
                @update:model-value="acmeChallengePort = Number($event) || 80"
              />
            </div>
          </div>
          <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
            <div class="flex-1 max-w-sm">
              <DfInput v-model="acmeContactEmail" :placeholder="t('securityAcmeEmailOptional')" />
            </div>
            <DfButton size="xs" variant="primary" :loading="busy === 'acme'" :disabled="busy !== ''" @click="prepareLetsEncrypt">
              {{ status?.tls_mode === 'lets_encrypt' ? t('securityReissueLetsEncrypt') : t('securityEnableLetsEncrypt') }}
            </DfButton>
          </div>
          <p class="text-[11px] text-[var(--text-muted)]">{{ t('securityAcmeActionHint') }}</p>
        </div>
      </details>
    </div>

    <!-- Certificate Details -->
    <div v-if="cert" class="p-4 space-y-2.5 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <strong class="inline-flex items-center gap-1.5 text-[var(--text-primary)]">
          <ShieldCheck class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('securityCertificateTitle') }}</span>
        </strong>
        <div class="flex flex-wrap items-center gap-1.5">
          <DfButton size="xs" variant="outline" @click="copyCurrentOrigin">
            <Copy class="h-3 w-3" />
            <span>{{ t('securityCopyAddress') }}</span>
          </DfButton>
          <DfButton v-if="cert.fingerprint_sha256" size="xs" variant="outline" @click="copyFingerprint">
            <Copy class="h-3 w-3" />
            <span>{{ t('securityCopyFingerprint') }}</span>
          </DfButton>
          <DfButton
            v-if="status?.tls_mode === 'self_signed'"
            size="xs"
            variant="outline"
            :loading="busy === 'regenerate'"
            :disabled="busy !== ''"
            @click="regenerateCert"
          >
            {{ t('securityRegenerateCertificate') }}
          </DfButton>
        </div>
      </div>

      <dl class="grid grid-cols-1 sm:grid-cols-2 gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3">
        <div>
          <dt class="text-[10.5px] text-[var(--text-muted)]">{{ t('securityCertIssuer') }}</dt>
          <dd class="font-medium text-[var(--text-primary)] break-all">{{ cert.issuer || '—' }}</dd>
        </div>
        <div>
          <dt class="text-[10.5px] text-[var(--text-muted)]">{{ t('securityCertValidity') }}</dt>
          <dd class="font-mono text-[11px] text-[var(--text-primary)]">{{ cert.not_before || '—' }} → {{ cert.not_after || '—' }}</dd>
        </div>
        <div v-if="cert.identifier">
          <dt class="text-[10.5px] text-[var(--text-muted)]">{{ t('securityCertIdentifier') }}</dt>
          <dd class="font-mono text-[11px] text-[var(--text-primary)]">{{ cert.identifier }}</dd>
        </div>
        <div v-if="certSanText">
          <dt class="text-[10.5px] text-[var(--text-muted)]">SAN</dt>
          <dd class="font-mono text-[11px] text-[var(--text-secondary)] break-all">{{ certSanText }}</dd>
        </div>
        <div v-if="status?.tls_mode === 'lets_encrypt'">
          <dt class="text-[10.5px] text-[var(--text-muted)]">{{ t('securityCertRenewal') }}</dt>
          <dd class="text-[var(--text-primary)]">{{ cert.renewal_status || t('securityCertRenewalUnknown') }}</dd>
        </div>
        <div class="sm:col-span-2">
          <dt class="text-[10.5px] text-[var(--text-muted)]">{{ t('securityFingerprintLabel') }}</dt>
          <dd class="font-mono text-[11px] text-[var(--accent-strong)] break-all select-all">{{ cert.fingerprint_sha256 || '—' }}</dd>
        </div>
      </dl>
    </div>

    <div v-else-if="status && status.tls_mode === 'off'" class="px-4 py-3 text-xs text-[var(--text-muted)]">
      {{ t('securityNoCertificate') }}
    </div>

    <!-- Prepare -> Activate Confirmation Modal -->
    <DfModal
      :open="Boolean(pendingPrepare)"
      :title="pendingPrepare?.mode === 'lets_encrypt' ? t('securityEnableLetsEncrypt') : t('securityEnableLocalHttps')"
      width="max-w-lg"
      @close="pendingPrepare = null"
    >
      <div v-if="pendingPrepare" class="space-y-3 text-xs text-[var(--text-secondary)]">
        <p>{{ pendingPrepare.mode === 'lets_encrypt' ? t('securityAcmeConfirm') : t('securityEnableConfirmIntro') }}</p>
        <ol v-if="pendingPrepare.mode !== 'lets_encrypt'" class="list-decimal pl-5 space-y-1 text-[var(--text-muted)]">
          <li>{{ t('securityEnableConfirmAddress') }}</li>
          <li>{{ t('securityEnableConfirmTrust') }}</li>
          <li>{{ t('securityEnableConfirmPlugin') }}</li>
          <li>{{ t('securityEnableConfirmMobileApp') }}</li>
        </ol>
        <div v-if="pendingPrepare.certificate" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 space-y-1.5">
          <div>
            <span class="text-[10.5px] text-[var(--text-muted)] block">{{ t('securityCertValidity') }}</span>
            <span class="font-mono text-[11px] text-[var(--text-primary)]">
              {{ pendingPrepare.certificate.not_before }} → {{ pendingPrepare.certificate.not_after }}
            </span>
          </div>
          <div>
            <span class="text-[10.5px] text-[var(--text-muted)] block">{{ t('securityFingerprintLabel') }}</span>
            <code class="font-mono text-[11px] text-[var(--accent-strong)] break-all select-all">
              {{ pendingPrepare.certificate.fingerprint_sha256 }}
            </code>
          </div>
        </div>
        <div v-if="pendingPrepare.warnings?.length" class="rounded-lg border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-2.5 text-[var(--warning)] space-y-1">
          <p v-for="(w, i) in pendingPrepare.warnings" :key="i">{{ w }}</p>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="pendingPrepare = null">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="busy === 'activate'" @click="confirmActivatePrepared">
          {{ t('securityEnableConfirmAction') }}
        </DfButton>
      </template>
    </DfModal>
  </section>
</template>

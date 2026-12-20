<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { Copy, Download, Eye, Globe, Heart, Plus, QrCode, RefreshCw, Star, Trash2, Zap } from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DevicePairingPanel from '@/components/common/DevicePairingPanel.vue'
import AppUpdateCard from './AppUpdateCard.vue'
import HonorsPane from './HonorsPane.vue'
import HubPrivacyCard from './HubPrivacyCard.vue'
import SecurityTlsCard from './SecurityTlsCard.vue'
import UiBundleCard from './UiBundleCard.vue'
import { configApi, pluginsApi, systemApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { copyToClipboard, downloadResponse } from '@/lib/browser'
import type { MirrorSource } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import {
  isAboutSectionDirty,
  isNetworkSectionDirty,
  isSecuritySectionDirty,
  isSharingSectionDirty,
} from './settingsDirty'

const props = defineProps<{
  section: 'network' | 'sharing' | 'security' | 'honors' | 'about'
}>()

const { t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()

// Network & Mirrors
const proxyUrlDraft = ref('')
const proxyTestResult = ref<{ ok: boolean; text: string } | null>(null)
const mirrors = ref<MirrorSource[]>([])
const mirrorTestResults = ref<Record<string, { ok: boolean; text: string }>>({})
const newMirrorName = ref('')
const newMirrorRaw = ref('')
const newMirrorClone = ref('')
const busy = ref(false)

// Sharing, Tunnel & Bot Token
const botToken = ref('')
const tunnelInfo = ref<Record<string, unknown> | null>(null)

// Security, Pairing & Devices
const newPass = ref('')
const confirmPass = ref('')
const loginHistory = ref<Array<{ at: string; ip: string; success: boolean }>>([])
const loginPage = ref(1)
const pairingPanelRef = ref<InstanceType<typeof DevicePairingPanel> | null>(null)

// About & Updates & Logs
const runtimeLogs = ref<{ retention_days: number; file_count: number; total_bytes: number } | null>(null)

const pagedLoginHistory = computed(() => {
  const start = (loginPage.value - 1) * 10
  return loginHistory.value.slice(start, start + 10)
})
const loginTotalPages = computed(() => Math.max(1, Math.ceil(loginHistory.value.length / 10)))

async function loadSubData() {
  if (props.section === 'network') {
    try {
      const res = await pluginsApi.mirrors()
      mirrors.value = res.mirrors || []
    } catch { /* ignore */ }
  } else if (props.section === 'sharing') {
    try {
      tunnelInfo.value = await systemApi.tunnelStatus()
    } catch { /* ignore */ }
  } else if (props.section === 'security') {
    try {
      const hist = await configApi.loginHistory()
      loginHistory.value = hist.entries || []
      loginPage.value = 1
    } catch { /* ignore */ }
    await nextTick()
    void pairingPanelRef.value?.initialize()
  } else if (props.section === 'about') {
    try {
      runtimeLogs.value = await systemApi.runtimeLogs()
    } catch { /* ignore */ }
  }
}

async function saveProxy(): Promise<boolean> {
  busy.value = true
  try {
    const patch: Record<string, unknown> = { proxy_enabled: Boolean(store.config.proxy_enabled) }
    if (proxyUrlDraft.value.trim()) patch.proxy_url = proxyUrlDraft.value.trim()
    await store.savePatch(patch)
    proxyUrlDraft.value = ''
    toast.success(t('settingsSaved'))
    return true
  } catch (err) { toast.error(errorMessage(err)); return false } finally { busy.value = false }
}

async function testProxy() {
  busy.value = true
  proxyTestResult.value = null
  try {
    const res = await configApi.test('proxy', proxyUrlDraft.value.trim() ? { proxy_url: proxyUrlDraft.value.trim() } : {})
    proxyTestResult.value = { ok: res.ok, text: res.message || res.error || (res.ok ? t('testSucceeded') : t('testFailed')) }
  } catch (err) {
    proxyTestResult.value = { ok: false, text: errorMessage(err) }
  } finally {
    busy.value = false
  }
}

async function clearProxy() {
  const ok = await toast.confirm({ title: t('networkProxy'), content: t('clearSelection'), danger: true })
  if (!ok) return
  busy.value = true
  try {
    await configApi.clearProxy()
    await store.load()
    toast.success(t('settingsSaved'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function addMirror(): Promise<boolean> {
  if (!newMirrorName.value.trim() || !newMirrorRaw.value.trim()) return false
  busy.value = true
  try {
    await pluginsApi.addMirror({
      name: newMirrorName.value.trim(),
      raw_prefix: newMirrorRaw.value.trim(),
      clone_prefix: newMirrorClone.value.trim() || newMirrorRaw.value.trim(),
      enabled: true,
    })
    newMirrorName.value = ''
    newMirrorRaw.value = ''
    newMirrorClone.value = ''
    await loadSubData()
    toast.success(t('settingsSaved'))
    return true
  } catch (err) { toast.error(errorMessage(err)); return false } finally { busy.value = false }
}

async function toggleMirrorEnabled(m: MirrorSource) {
  if (!m.id) return
  try {
    await pluginsApi.updateMirror(m.id, { ...m, enabled: m.enabled === false })
    await loadSubData()
  } catch (err) { toast.error(errorMessage(err)) }
}

async function testAllMirrors() {
  busy.value = true
  try {
    const res = await pluginsApi.testMirrors()
    const next: Record<string, { ok: boolean; text: string }> = {}
    for (const item of res.results || []) {
      const id = String(item.mirror_id || '')
      if (!id) continue
      next[id] = item.ok
        ? { ok: true, text: t('mirrorAvailable', { ms: item.elapsed_ms || 0 }) }
        : { ok: false, text: t('mirrorFailed', { reason: item.error || item.status || t('requestFailed') }) }
    }
    mirrorTestResults.value = next
    if (res.ok) toast.success(t('mirrorTestDone'))
    else toast.error(res.error || t('allMirrorTestsFailed'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function removeMirror(m: MirrorSource) {
  if (!m.id) return
  const ok = await toast.confirm({ title: t('delete'), content: m.name, danger: true })
  if (!ok) return
  try {
    await pluginsApi.removeMirror(m.id)
    await loadSubData()
    toast.success(t('deleted'))
  } catch (err) { toast.error(errorMessage(err)) }
}

async function saveSharing(): Promise<boolean> {
  busy.value = true
  try {
    const patch: Record<string, unknown> = { public_base_url: store.config.public_base_url || '' }
    if (store.config.web_cors_origins_source !== 'env') {
      patch.web_cors_origins = store.config.web_cors_origins || ''
    }
    await store.savePatch(patch)
    toast.success(t('settingsSaved'))
    return true
  } catch (err) { toast.error(errorMessage(err)); return false } finally { busy.value = false }
}

async function revealToken() {
  try {
    const res = await configApi.botToken('reveal')
    botToken.value = res.token
  } catch (err) { toast.error(errorMessage(err)) }
}

async function regenerateToken() {
  const ok = await toast.confirm({ title: t('botApiTitle'), content: t('confirm'), danger: true })
  if (!ok) return
  try {
    const res = await configApi.botToken('regenerate')
    botToken.value = res.token
    toast.success(t('settingsSaved'))
  } catch (err) { toast.error(errorMessage(err)) }
}

async function copyToken() {
  if (!botToken.value) await revealToken()
  if (!botToken.value) return
  if (await copyToClipboard(botToken.value)) toast.success(t('botApiTokenCopied'))
}

async function savePassword(): Promise<boolean> {
  if (newPass.value.length < 6) { toast.error(t('passwordTooShort')); return false }
  if (newPass.value !== confirmPass.value) { toast.error(t('passwordMismatch')); return false }
  try {
    await configApi.updateAccessPassword(newPass.value)
    newPass.value = confirmPass.value = ''
    toast.success(t('accessPasswordUpdated'))
    return true
  } catch (err) { toast.error(errorMessage(err)); return false }
}

async function saveMaintenanceSettings(): Promise<boolean> {
  busy.value = true
  try {
    await store.savePatch({
      update_channel: store.config.update_channel || 'stable',
      test_timeout_seconds: Number(store.config.test_timeout_seconds || 15),
    })
    toast.success(t('settingsSaved'))
    return true
  } catch (err) { toast.error(errorMessage(err)); return false } finally { busy.value = false }
}

const isDirty = computed(() => {
  if (!store.loaded) return false
  if (props.section === 'network') {
    return isNetworkSectionDirty(store.config, store.savedConfig, {
      proxyUrl: proxyUrlDraft.value,
      mirrorName: newMirrorName.value,
      mirrorRaw: newMirrorRaw.value,
      mirrorClone: newMirrorClone.value,
    })
  }
  if (props.section === 'sharing') return isSharingSectionDirty(store.config, store.savedConfig)
  if (props.section === 'security') return isSecuritySectionDirty({ newPass: newPass.value, confirmPass: confirmPass.value })
  if (props.section === 'about') return isAboutSectionDirty(store.config, store.savedConfig)
  return false
})

async function save(): Promise<boolean> {
  if (props.section === 'network') {
    let ok = true
    const proxyChanged = Boolean(store.config.proxy_enabled) !== Boolean(store.savedConfig.proxy_enabled) || Boolean(proxyUrlDraft.value.trim())
    if (proxyChanged) ok = await saveProxy()
    if (ok && newMirrorName.value.trim() && newMirrorRaw.value.trim()) ok = await addMirror()
    return ok
  }
  if (props.section === 'sharing') return saveSharing()
  if (props.section === 'security') return savePassword()
  if (props.section === 'about') return saveMaintenanceSettings()
  return true
}

function discard() {
  store.revertConfig()
  proxyUrlDraft.value = ''
  newMirrorName.value = ''
  newMirrorRaw.value = ''
  newMirrorClone.value = ''
  newPass.value = ''
  confirmPass.value = ''
}

defineExpose({ isDirty, saving: busy, save, discard })

async function refreshTunnelStatus() {
  busy.value = true
  try {
    tunnelInfo.value = await systemApi.tunnelStatus()
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function copyTunnelUrl() {
  const url = String(tunnelInfo.value?.public_url || tunnelInfo.value?.url || '').trim()
  if (!url) return
  if (await copyToClipboard(url)) toast.success(t('copied'))
}

async function clearLogs() {
  const ok = await toast.confirm({ title: t('runtimeLogsClearTitle'), content: t('runtimeLogsClearConfirm'), danger: true })
  if (!ok) return
  try {
    await systemApi.clearRuntimeLogs()
    await loadSubData()
    toast.success(t('deleted'))
  } catch (err) { toast.error(errorMessage(err)) }
}

async function exportLogs() {
  try {
    const res = await systemApi.exportRuntimeLogs()
    await downloadResponse(res, 'DiceFrame-runtime-logs.zip')
  } catch (err) { toast.error(errorMessage(err)) }
}

function formatBytes(n = 0): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

watch(() => props.section, () => { void loadSubData() })
onMounted(loadSubData)
</script>

<template>
  <!-- NETWORK & MIRRORS (Duplicate pairing cards removed!) -->
  <div v-if="section === 'network'" class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex items-center justify-between gap-2">
        <h3 class="text-sm font-semibold">{{ t('networkProxy') }}</h3>
        <span v-if="store.config.proxy_source" class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[11px] font-mono text-[var(--text-muted)]">
          {{ store.config.proxy_source }}
        </span>
      </header>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <strong class="text-[13px] font-medium">{{ t('proxy') }}</strong>
        <DfSwitch :model-value="Boolean(store.config.proxy_enabled)" @update:model-value="store.config.proxy_enabled = $event" />
      </div>
      <div class="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <strong class="text-[13px] font-medium">{{ t('proxyUrl') }}</strong>
        <div class="w-full sm:w-80"><DfInput v-model="proxyUrlDraft" :placeholder="store.config.proxy_url || 'http://127.0.0.1:7890'" /></div>
      </div>
      <div v-if="proxyTestResult" class="px-4 py-2.5 text-xs" :class="proxyTestResult.ok ? 'text-[var(--success)]' : 'text-[var(--danger)]'">
        {{ proxyTestResult.text }}
      </div>
      <footer class="px-4 py-3 bg-[var(--bg-canvas)]/35 flex flex-wrap gap-2 justify-between">
        <div class="flex gap-2">
          <DfButton size="sm" variant="outline" :loading="busy" @click="testProxy"><Zap class="h-3.5 w-3.5" /><span>{{ t('testConnection') }}</span></DfButton>
          <DfButton size="sm" variant="ghost" :loading="busy" @click="clearProxy">{{ t('clearSelection') }}</DfButton>
        </div>
        <DfButton size="sm" variant="primary" :loading="busy" @click="saveProxy">{{ t('saveAction') }}</DfButton>
      </footer>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-sm font-semibold">{{ t('pluginMirrorsTab') }}</h3>
          <p class="text-xs text-[var(--text-muted)]">{{ t('pluginMirrorSettingsLink') }}</p>
        </div>
        <DfButton size="xs" variant="outline" :loading="busy" @click="testAllMirrors">
          <Zap class="h-3.5 w-3.5" />
          <span>{{ t('testConnection') }}</span>
        </DfButton>
      </header>
      <div class="p-4 space-y-2.5">
        <div v-for="m in mirrors" :key="m.id || m.raw_prefix || m.url" class="flex items-center justify-between gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2.5">
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2">
              <strong class="text-xs font-semibold truncate">{{ m.name }}</strong>
              <span
                v-if="m.id && mirrorTestResults[m.id]"
                class="px-1.5 py-0.5 rounded text-[10.5px] font-mono"
                :class="mirrorTestResults[m.id].ok ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--danger-soft)] text-[var(--danger)]'"
              >
                {{ mirrorTestResults[m.id].text }}
              </span>
            </div>
            <small class="block text-[11px] font-mono text-[var(--text-muted)] truncate">{{ m.raw_prefix || m.url }}</small>
            <small v-if="m.clone_prefix && m.clone_prefix !== m.raw_prefix" class="block text-[10.5px] font-mono text-[var(--text-muted)] truncate">{{ m.clone_prefix }}</small>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <DfSwitch v-if="m.id" :model-value="m.enabled !== false" @update:model-value="toggleMirrorEnabled(m)" />
            <DfButton v-if="m.id" size="xs" variant="danger" @click="removeMirror(m)">
              <Trash2 class="h-3.5 w-3.5" />
            </DfButton>
          </div>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-2">
          <DfInput v-model="newMirrorName" :placeholder="t('name')" />
          <DfInput v-model="newMirrorRaw" :placeholder="t('mirrorRawPlaceholder')" />
          <div class="flex gap-2">
            <DfInput v-model="newMirrorClone" :placeholder="t('mirrorClonePlaceholder')" />
            <DfButton size="sm" variant="primary" :loading="busy" :disabled="!newMirrorName.trim() || !newMirrorRaw.trim()" @click="addMirror">
              <Plus class="h-3.5 w-3.5" />
            </DfButton>
          </div>
        </div>
      </div>
    </section>
  </div>

  <!-- SHARING & BOT API -->
  <div v-else-if="section === 'sharing'" class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
      <h3 class="text-sm font-semibold">{{ t('sharingLinkAddress') }}</h3>
      <div class="space-y-1">
        <label class="text-xs text-[var(--text-secondary)]">{{ t('publicBaseUrl') }}</label>
        <DfInput v-model="store.config.public_base_url" :placeholder="t('publicBaseUrlPlaceholder')" />
      </div>
      <div class="space-y-1">
        <label class="text-xs text-[var(--text-secondary)]">
          {{ t('corsOriginsTitle') }}
          <span v-if="store.config.web_cors_origins_source === 'env'" class="ml-1.5 text-[10.5px] font-mono text-[var(--warning)]">(ENV)</span>
        </label>
        <textarea
          v-model="store.config.web_cors_origins"
          :disabled="store.config.web_cors_origins_source === 'env'"
          rows="2"
          class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 text-xs text-[var(--text-primary)] outline-none disabled:opacity-50"
        />
      </div>
      <div class="flex justify-end">
        <DfButton size="sm" variant="primary" :loading="busy" @click="saveSharing">{{ t('saveAction') }}</DfButton>
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3">
      <h3 class="text-sm font-semibold">{{ t('botApiTitle') }}</h3>
      <p class="text-xs text-[var(--text-muted)]">{{ t('botApiHelp') }}</p>
      <DfInput :model-value="botToken || (store.config.bot_token?.masked || '')" readonly />
      <div class="flex flex-wrap gap-2">
        <DfButton size="sm" @click="revealToken"><Eye class="h-3.5 w-3.5" /><span>{{ t('showBotApiToken') }}</span></DfButton>
        <DfButton size="sm" @click="copyToken"><Copy class="h-3.5 w-3.5" /><span>{{ t('copyBotApiToken') }}</span></DfButton>
        <DfButton size="sm" variant="outline" :disabled="store.config.bot_token_source === 'env'" @click="regenerateToken">
          <RefreshCw class="h-3.5 w-3.5" /><span>{{ t('reset') }}</span>
        </DfButton>
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-sm font-semibold inline-flex items-center gap-2"><Globe class="h-4 w-4 text-[var(--accent-strong)]" />{{ t('tunnelTitle') }}</h3>
        <div class="flex items-center gap-2">
          <span
            class="px-2 py-0.5 rounded-full text-[11px] font-medium"
            :class="tunnelInfo?.public_url || tunnelInfo?.url
              ? 'bg-[var(--success-soft)] text-[var(--success)]'
              : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
          >
            {{ tunnelInfo?.public_url || tunnelInfo?.url ? t('tunnelStatusActive') : t('tunnelStatusIdle') }}
          </span>
          <DfButton size="xs" variant="outline" :loading="busy" @click="refreshTunnelStatus">
            <RefreshCw class="h-3.5 w-3.5" />
            <span>{{ t('refresh') }}</span>
          </DfButton>
        </div>
      </div>
      <p class="text-xs text-[var(--text-muted)] leading-relaxed">{{ t('tunnelPluginManagedHint') }}</p>
      <div v-if="tunnelInfo?.public_url || tunnelInfo?.url" class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3 py-2">
        <span class="text-xs font-mono text-[var(--accent-strong)] truncate">
          {{ tunnelInfo.public_url || tunnelInfo.url }}
        </span>
        <DfButton size="xs" variant="outline" @click="copyTunnelUrl">
          <Copy class="h-3 w-3" />
          <span>{{ t('copy') }}</span>
        </DfButton>
      </div>
    </section>
  </div>

  <!-- SECURITY, SINGLE DEVICE PAIRING CARD & PAGINATED LOGIN HISTORY -->
  <div v-else-if="section === 'security'" class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3.5">
      <div class="flex items-center justify-between">
        <h3 class="text-sm font-semibold">{{ t('accessPassword') }}</h3>
        <span v-if="store.config.access_password?.configured" class="text-xs font-mono text-[var(--success)]">
          {{ store.config.access_password.masked || t('ready') }}
        </span>
      </div>
      <p class="text-xs text-[var(--text-muted)]">{{ t('accessPasswordHelp') }}</p>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfInput v-model="newPass" type="password" :placeholder="t('newPassword')" />
        <DfInput v-model="confirmPass" type="password" :placeholder="t('repeatPassword')" />
      </div>
      <div class="flex justify-end">
        <DfButton size="sm" variant="primary" @click="savePassword">{{ t('savePassword') }}</DfButton>
      </div>
    </section>

    <!-- HTTPS / TLS Transport & Certificates -->
    <SecurityTlsCard />

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex items-center justify-between gap-2">
        <h3 class="text-sm font-semibold inline-flex items-center gap-2"><QrCode class="h-4 w-4 text-[var(--accent-strong)]" />{{ t('devicePairingTitle') }}</h3>
      </header>
      <div class="p-4">
        <DevicePairingPanel ref="pairingPanelRef" :public-base-url="store.config.public_base_url || ''" />
      </div>
    </section>

    <HubPrivacyCard />

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex items-center justify-between">
        <h3 class="text-sm font-semibold">{{ t('recentLogins') }} ({{ loginHistory.length }})</h3>
        <DfButton size="xs" @click="loadSubData"><RefreshCw class="h-3 w-3" /><span>{{ t('refresh') }}</span></DfButton>
      </header>
      <div class="p-4 space-y-1.5">
        <p v-if="!loginHistory.length" class="text-xs text-[var(--text-muted)]">{{ t('noLoginHistory') }}</p>
        <div v-for="(item, i) in pagedLoginHistory" :key="i" class="flex items-center justify-between text-xs px-3 py-2 rounded-lg bg-[var(--bg-surface-2)]">
          <span class="text-[var(--text-secondary)]">{{ new Date(item.at).toLocaleString() }}</span>
          <code class="font-mono text-[var(--text-muted)]">{{ item.ip }}</code>
          <span :class="item.success ? 'text-[var(--success)]' : 'text-[var(--danger)]'">{{ item.success ? t('loginSucceeded') : t('loginFailed') }}</span>
        </div>
        <div v-if="loginTotalPages > 1" class="pt-2 flex items-center justify-end gap-2 text-xs">
          <DfButton size="xs" :disabled="loginPage <= 1" @click="loginPage--">←</DfButton>
          <span class="font-mono text-[var(--text-muted)]">{{ loginPage }} / {{ loginTotalPages }}</span>
          <DfButton size="xs" :disabled="loginPage >= loginTotalPages" @click="loginPage++">→</DfButton>
        </div>
      </div>
    </section>
  </div>

  <!-- HONORS CABINET & COMMUNITY WALL -->
  <HonorsPane v-else-if="section === 'honors'" />

  <!-- ABOUT DICEFRAME + UPDATES + ROLLBACK + LOGS -->
  <div v-else class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-5">
      <header class="flex items-start gap-4">
        <BrandLogo :size="52" :with-text="false" />
        <div class="space-y-1">
          <h3 class="text-[17px] font-bold text-[var(--text-primary)]">{{ t('aboutDiceFrame') }}</h3>
          <p class="text-[13px] text-[var(--text-secondary)] leading-relaxed">{{ t('aboutIntro1') }}</p>
          <p class="text-xs text-[var(--text-muted)] leading-relaxed">{{ t('aboutIntro2') }}</p>
        </div>
      </header>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
        <article class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-4 space-y-2">
          <h4 class="text-[13px] font-bold text-[var(--text-primary)]">{{ t('whatCanDo') }}</h4>
          <ul class="list-disc pl-4 space-y-1 text-xs text-[var(--text-secondary)]">
            <li>{{ t('aboutFeature1') }}</li>
            <li>{{ t('aboutFeature2') }}</li>
            <li>{{ t('aboutFeature3') }}</li>
            <li>{{ t('aboutFeature4') }}</li>
            <li>{{ t('aboutFeature5') }}</li>
          </ul>
        </article>
        <article class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-4 space-y-2">
          <h4 class="text-[13px] font-bold text-[var(--text-primary)]">{{ t('disclaimer') }}</h4>
          <p class="text-xs text-[var(--text-muted)] leading-relaxed">{{ t('disclaimerText') }}</p>
        </article>
      </div>

      <!-- All 8 Original About Links Preserved -->
      <nav class="grid grid-cols-2 sm:grid-cols-4 gap-2">
        <a href="https://diceframe.com" target="_blank" rel="noopener" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('officialWebsite') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">diceframe.com</strong>
        </a>
        <a href="https://diceframe.com/docs?doc=guide" target="_blank" rel="noopener" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('guideDocs') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">diceframe.com/docs</strong>
        </a>
        <a href="https://github.com/diceframe/diceframe" target="_blank" rel="noopener" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('projectAddress') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">diceframe/diceframe</strong>
        </a>
        <a href="https://github.com/diceframe/diceframe/issues" target="_blank" rel="noopener" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('issueFeedback') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">{{ t('submitIssue') }}</strong>
        </a>
        <a href="https://github.com/diceframe/diceframe-mobile" target="_blank" rel="noopener" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('androidClientLabel') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">diceframe-mobile</strong>
        </a>
        <a href="https://github.com/diceframe/diceframe/graphs/contributors" target="_blank" rel="noopener" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('honorsContributors') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">GitHub</strong>
        </a>
        <a href="#/legal/terms" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('honorsLegal') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">{{ t('legalTermsTitle') }}</strong>
        </a>
        <a href="#/legal/privacy" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('honorsLegal') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">{{ t('legalPrivacyTitle') }}</strong>
        </a>
      </nav>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <a href="https://github.com/diceframe/diceframe" target="_blank" rel="noopener" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3.5 hover:brightness-110 transition-all">
          <strong class="inline-flex items-center gap-1.5 text-[13px] font-semibold text-[var(--text-primary)]"><Star class="h-4 w-4 text-[var(--accent-strong)]" />{{ t('starOnGithub') }}</strong>
          <small class="block text-xs text-[var(--text-muted)] mt-1">{{ t('starOnGithubHint') }}</small>
        </a>
        <a href="https://afdian.com/a/EOEOY" target="_blank" rel="noopener" class="rounded-xl border border-[color-mix(in_srgb,var(--danger)_34%,transparent)] bg-[var(--danger-soft)] p-3.5 hover:brightness-110 transition-all">
          <strong class="inline-flex items-center gap-1.5 text-[13px] font-semibold text-[var(--text-primary)]"><Heart class="h-4 w-4 text-[var(--danger)]" />{{ t('supportProject') }}</strong>
          <small class="block text-xs text-[var(--text-muted)] mt-1">{{ t('supportProjectText') }}</small>
        </a>
      </div>
    </section>

    <!-- Updates, Channel, Rollback, Test Timeout & Runtime Logs -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <AppUpdateCard />

      <div class="px-4 py-3.5 flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-3">
          <strong class="text-[13px] font-semibold">{{ t('timeoutSecondsLabel') }}</strong>
          <input
            type="number"
            min="5"
            max="300"
            :value="Number(store.config.test_timeout_seconds ?? 15)"
            class="h-8 w-24 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-xs text-[var(--text-primary)]"
            @input="store.config.test_timeout_seconds = Number(($event.target as HTMLInputElement).value) || 15"
          />
        </div>
        <DfButton size="xs" variant="primary" :loading="busy" @click="saveMaintenanceSettings">{{ t('saveAction') }}</DfButton>
      </div>

      <div class="px-4 py-3.5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <strong class="block text-[13px] font-semibold">{{ t('runtimeLogsTitle') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">
            {{ runtimeLogs ? `${t('runtimeLogsUsage', { count: runtimeLogs.file_count, size: formatBytes(runtimeLogs.total_bytes) })} · ${runtimeLogs.retention_days}d` : t('runtimeLogsUnavailable') }}
          </small>
        </div>
        <div class="flex gap-2">
          <DfButton size="xs" :disabled="!runtimeLogs?.file_count" @click="exportLogs"><Download class="h-3.5 w-3.5" /><span>{{ t('runtimeLogsExportAction') }}</span></DfButton>
          <DfButton size="xs" variant="danger" @click="clearLogs"><Trash2 class="h-3.5 w-3.5" /><span>{{ t('runtimeLogsClearAction') }}</span></DfButton>
        </div>
      </div>
    </section>

    <UiBundleCard />
  </div>
</template>

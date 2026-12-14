<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Copy, Download, ExternalLink, Eye, Globe, Heart, Lock, Plus, QrCode, RefreshCw, Star, Trash2, Trophy, Zap } from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfQrCode from '@/components/common/DfQrCode.vue'
import AppUpdateCard from './AppUpdateCard.vue'
import UiBundleCard from './UiBundleCard.vue'
import { configApi, pluginsApi, systemApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { MirrorSource } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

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
const mirrorTestResults = ref<Record<string, unknown>>({})
const newMirrorName = ref('')
const newMirrorRaw = ref('')
const newMirrorClone = ref('')
const busy = ref(false)

// Sharing, Tunnel & Bot Token
const botToken = ref('')
const tunnelInfo = ref<Record<string, unknown> | null>(null)

// Security, Pairing, Transport TLS & Devices
const newPass = ref('')
const confirmPass = ref('')
const loginHistory = ref<Array<{ at: string; ip: string; success: boolean }>>([])
const loginPage = ref(1)
const devices = ref<Array<Record<string, unknown>>>([])
const securityTransport = ref<Record<string, unknown> | null>(null)
const securityPreparedToken = ref('')
const hubPrefs = ref<Record<string, unknown> | null>(null)
const pairingCode = ref('')
const pairingAddresses = ref<Array<{ url: string; label?: string }>>([])
const pairingSelectedUrl = ref('')
const pairingLeftSec = ref(0)
let pairingTimer: number | null = null

const pairingQrValue = computed(() => {
  if (!pairingCode.value) return ''
  const base = pairingSelectedUrl.value.trim().replace(/\/+$/, '')
  if (!base) return pairingCode.value
  return `${base}/#/login?pair=${encodeURIComponent(pairingCode.value)}`
})

// Honors, 3D Badge Inspector & Community Wall
const honorToken = ref('')
const honorsState = ref<Record<string, unknown> | null>(null)
const honorsWall = ref<Array<Record<string, unknown>>>([])
const wallSearch = ref('')
const showHonorsInPlay = ref(localStorage.getItem('df_v3_show_honors_in_play') !== '0')
const inspectingBadge = ref<Record<string, unknown> | null>(null)
const badgeTilt = ref({ x: 0, y: 0 })
const badgeFlipped = ref(false)

function toggleShowHonorsInPlay(v: boolean) {
  showHonorsInPlay.value = v
  try { localStorage.setItem('df_v3_show_honors_in_play', v ? '1' : '0') } catch { /* ignore */ }
}

function onBadgeMouseMove(e: MouseEvent) {
  const el = e.currentTarget as HTMLElement
  const rect = el.getBoundingClientRect()
  const nx = ((e.clientX - rect.left) / rect.width - 0.5) * 2
  const ny = ((e.clientY - rect.top) / rect.height - 0.5) * 2
  badgeTilt.value = { x: Math.round(-ny * 18), y: Math.round(nx * 18) }
}

const filteredHonorsWall = computed(() => {
  const q = wallSearch.value.trim().toLowerCase()
  if (!q) return honorsWall.value
  return honorsWall.value.filter(entry => JSON.stringify(entry).toLowerCase().includes(q))
})

// About & Updates & Logs
const runtimeLogs = ref<{ retention_days: number; file_count: number; total_bytes: number } | null>(null)

const pagedLoginHistory = computed(() => {
  const start = (loginPage.value - 1) * 10
  return loginHistory.value.slice(start, start + 10)
})
const loginTotalPages = computed(() => Math.max(1, Math.ceil(loginHistory.value.length / 10)))

const honorBadges = computed(() => {
  const st = honorsState.value
  if (!st) return []
  const active = (st.active && typeof st.active === 'object' ? st.active : null) as Record<string, unknown> | null
  const catalog = Array.isArray(st.catalog) ? (st.catalog as Array<Record<string, unknown>>) : []
  const raw = active?.badges || st.badges || st.unlocked_badges || (st.plaque as Record<string, unknown> | undefined)?.badges || []
  if (!Array.isArray(raw)) return []
  return raw.map((b) => {
    if (typeof b === 'string') {
      const cat = catalog.find(c => String(c.id || c.badge_id) === b)
      return cat ? { id: b, name: cat.name || cat.title || b, description: cat.description || '' } : { id: b, name: b }
    }
    return b as Record<string, unknown>
  })
})

function clearPairingTimer() {
  if (pairingTimer) {
    window.clearInterval(pairingTimer)
    pairingTimer = null
  }
}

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
      const [hist, dev, sec, net] = await Promise.allSettled([
        configApi.loginHistory(),
        systemApi.devices(),
        systemApi.securityStatus(),
        systemApi.networkAddresses(),
      ])
      if (hist.status === 'fulfilled') loginHistory.value = hist.value.entries || []
      if (dev.status === 'fulfilled') devices.value = dev.value.devices || []
      if (sec.status === 'fulfilled') securityTransport.value = sec.value
      if (net.status === 'fulfilled') {
        pairingAddresses.value = net.value.addresses || []
        if (!pairingSelectedUrl.value && pairingAddresses.value.length) {
          pairingSelectedUrl.value = pairingAddresses.value[0].url
        }
      }
      if (!pairingSelectedUrl.value) pairingSelectedUrl.value = window.location.origin
    } catch { /* ignore */ }
  } else if (props.section === 'honors') {
    try {
      const [st, wall] = await Promise.allSettled([systemApi.honorsState(), systemApi.honorsWall({ page: 1, limit: 48 })])
      if (st.status === 'fulfilled') honorsState.value = st.value
      if (wall.status === 'fulfilled') {
        const raw = wall.value.items || wall.value.entries || wall.value.holders || wall.value.wall || []
        honorsWall.value = Array.isArray(raw) ? (raw as Array<Record<string, unknown>>) : []
      }
    } catch { /* ignore */ }
  } else if (props.section === 'about') {
    try {
      runtimeLogs.value = await systemApi.runtimeLogs()
    } catch { /* ignore */ }
  }
}

async function saveProxy() {
  busy.value = true
  try {
    const patch: Record<string, unknown> = { proxy_enabled: Boolean(store.config.proxy_enabled) }
    if (proxyUrlDraft.value.trim()) patch.proxy_url = proxyUrlDraft.value.trim()
    await store.savePatch(patch)
    proxyUrlDraft.value = ''
    toast.success(t('settingsSaved'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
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

async function addMirror() {
  if (!newMirrorName.value.trim() || !newMirrorRaw.value.trim()) return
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
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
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
    mirrorTestResults.value = res.results || {}
    toast.success(t('testSucceeded'))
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

async function saveSharing() {
  busy.value = true
  try {
    const patch: Record<string, unknown> = { public_base_url: store.config.public_base_url || '' }
    if (store.config.web_cors_origins_source !== 'env') {
      patch.web_cors_origins = store.config.web_cors_origins || ''
    }
    await store.savePatch(patch)
    toast.success(t('settingsSaved'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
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
  await navigator.clipboard.writeText(botToken.value)
  toast.success(t('botApiTokenCopied'))
}

async function savePassword() {
  if (newPass.value.length < 6) { toast.error(t('passwordTooShort')); return }
  if (newPass.value !== confirmPass.value) { toast.error(t('passwordMismatch')); return }
  try {
    await configApi.updateAccessPassword(newPass.value)
    newPass.value = confirmPass.value = ''
    toast.success(t('accessPasswordUpdated'))
  } catch (err) { toast.error(errorMessage(err)) }
}

async function saveMaintenanceSettings() {
  busy.value = true
  try {
    await store.savePatch({
      update_channel: store.config.update_channel || 'stable',
      test_timeout_seconds: Number(store.config.test_timeout_seconds || 15),
    })
    toast.success(t('settingsSaved'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function toggleTunnel(publish: boolean) {
  busy.value = true
  try {
    tunnelInfo.value = publish ? await systemApi.tunnelPublish() : await systemApi.tunnelRelease()
    toast.success(publish ? t('tunnelPublish') : t('tunnelRelease'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function createPairing() {
  busy.value = true
  try {
    const res = await systemApi.createPairing()
    pairingCode.value = String(res.code || res.url || '')
    clearPairingTimer()
    const sec = Number(res.expires_in || 300)
    pairingLeftSec.value = sec
    pairingTimer = window.setInterval(() => {
      pairingLeftSec.value = Math.max(0, pairingLeftSec.value - 1)
      if (pairingLeftSec.value === 0) {
        pairingCode.value = ''
        clearPairingTimer()
      }
    }, 1000)
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function revokeDevice(id: string, name: string) {
  const ok = await toast.confirm({ title: t('delete'), content: name, danger: true })
  if (!ok) return
  try {
    await systemApi.revokeDevice(id)
    await loadSubData()
    toast.success(t('deleted'))
  } catch (err) { toast.error(errorMessage(err)) }
}

async function runSecurityAction(action: 'prepare' | 'activate' | 'disable' | 'regenerate') {
  busy.value = true
  try {
    if (action === 'regenerate') {
      securityTransport.value = await systemApi.regenerateSelfSigned()
    } else if (action === 'prepare') {
      const res = await systemApi.securityAction('prepare', { mode: 'self_signed' })
      securityTransport.value = res
      securityPreparedToken.value = String(res.token || (res.prepared as Record<string, unknown> | undefined)?.token || '')
    } else if (action === 'activate') {
      const tok = securityPreparedToken.value || String((securityTransport.value?.prepared as Record<string, unknown> | undefined)?.token || '')
      securityTransport.value = await systemApi.securityAction('activate', tok ? { token: tok } : {})
      securityPreparedToken.value = ''
    } else {
      securityTransport.value = await systemApi.securityAction('disable')
    }
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function revokeAllDevices() {
  const ok = await toast.confirm({ title: t('revokeAllDevices'), content: t('revokeAllDevices'), danger: true })
  if (!ok) return
  try {
    await systemApi.revokeAllDevices()
    await loadSubData()
    toast.success(t('deleted'))
  } catch (err) { toast.error(errorMessage(err)) }
}

async function activateHonor() {
  if (!honorToken.value.trim()) return
  busy.value = true
  try {
    honorsState.value = await systemApi.honorsActivate(honorToken.value.trim())
    honorToken.value = ''
    toast.success(t('activateHonor'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function clearHonors() {
  const ok = await toast.confirm({ title: t('delete'), content: t('honorsCabinetTitle'), danger: true })
  if (!ok) return
  busy.value = true
  try {
    await systemApi.honorsClear()
    honorsState.value = await systemApi.honorsState().catch(() => null)
    toast.success(t('deleted'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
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
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'DiceFrame-runtime-logs.zip'
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) { toast.error(errorMessage(err)) }
}

function formatBytes(n = 0): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

watch(() => props.section, () => { void loadSubData() })
onMounted(loadSubData)
onUnmounted(clearPairingTimer)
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
              <span v-if="m.id && mirrorTestResults[m.id]" class="text-[10.5px] font-mono text-[var(--accent-strong)]">
                {{ typeof mirrorTestResults[m.id] === 'object' ? JSON.stringify(mirrorTestResults[m.id]) : mirrorTestResults[m.id] }}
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
      <div class="flex items-center justify-between gap-2">
        <h3 class="text-sm font-semibold inline-flex items-center gap-2"><Globe class="h-4 w-4 text-[var(--accent-strong)]" />{{ t('tunnelTitle') }}</h3>
        <div class="flex gap-2">
          <DfButton size="xs" variant="primary" :loading="busy" @click="toggleTunnel(true)">{{ t('tunnelPublish') }}</DfButton>
          <DfButton size="xs" variant="outline" :loading="busy" @click="toggleTunnel(false)">{{ t('tunnelRelease') }}</DfButton>
        </div>
      </div>
      <p v-if="tunnelInfo?.public_url || tunnelInfo?.url" class="text-xs font-mono text-[var(--accent-strong)]">
        {{ tunnelInfo.public_url || tunnelInfo.url }}
      </p>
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
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-sm font-semibold inline-flex items-center gap-2">
          <Lock class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('securityTransportTitle') }}</span>
        </h3>
        <span
          class="px-2.5 py-0.5 rounded-full text-xs font-medium"
          :class="securityTransport?.https_enabled || securityTransport?.active
            ? 'bg-[var(--success-soft)] text-[var(--success)]'
            : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
        >
          {{ securityTransport?.https_enabled || securityTransport?.active ? t('securityHttpsActive') : t('securityHttpOnly') }}
        </span>
      </header>
      <div class="p-4 space-y-3">
        <div v-if="securityTransport" class="flex flex-wrap gap-2 text-xs text-[var(--text-secondary)]">
          <span class="px-2.5 py-1 rounded-lg bg-[var(--bg-surface-2)]">
            {{ t('securityStatusLabel') }}: <strong class="font-mono text-[var(--text-primary)]">{{ securityTransport.mode || securityTransport.state || securityTransport.status || (securityTransport.https_enabled ? 'https' : 'http') }}</strong>
          </span>
          <span v-if="securityTransport.https_url || securityTransport.url" class="px-2.5 py-1 rounded-lg bg-[var(--bg-surface-2)] font-mono text-[var(--accent-strong)]">
            {{ securityTransport.https_url || securityTransport.url }}
          </span>
        </div>
        <div class="flex flex-wrap gap-2">
          <DfButton size="xs" variant="outline" :loading="busy" @click="runSecurityAction('prepare')">{{ t('securityPrepare') }}</DfButton>
          <DfButton size="xs" variant="primary" :loading="busy" @click="runSecurityAction('activate')">{{ t('securityActivate') }}</DfButton>
          <DfButton size="xs" variant="outline" :loading="busy" @click="runSecurityAction('disable')">{{ t('securityDisable') }}</DfButton>
          <DfButton size="xs" variant="outline" :loading="busy" @click="runSecurityAction('regenerate')">{{ t('securityRegenerateCert') }}</DfButton>
        </div>
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-sm font-semibold inline-flex items-center gap-2"><QrCode class="h-4 w-4 text-[var(--accent-strong)]" />{{ t('devicePairingTitle') }}</h3>
        <div class="flex items-center gap-2">
          <DfButton size="xs" variant="primary" :loading="busy" @click="createPairing">{{ t('generatePairingCode') }}</DfButton>
          <DfButton v-if="devices.length" size="xs" variant="danger" @click="revokeAllDevices">{{ t('revokeAllDevices') }}</DfButton>
        </div>
      </header>
      <div class="p-4 space-y-2.5">
        <div v-if="pairingAddresses.length" class="max-w-md space-y-1">
          <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('pairingAddressLabel') }}</label>
          <DfSelect v-model="pairingSelectedUrl" size="xs">
            <option v-for="addr in pairingAddresses" :key="addr.url" :value="addr.url">
              {{ addr.label ? `${addr.label} · ${addr.url}` : addr.url }}
            </option>
          </DfSelect>
        </div>
        <div v-if="pairingQrValue" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-4 flex flex-col sm:flex-row items-center gap-4">
          <DfQrCode :value="pairingQrValue" :size="168" />
          <div class="min-w-0 flex-1 space-y-2 text-center sm:text-left">
            <span class="block font-mono text-xs font-bold text-[var(--accent-strong)] break-all select-all">{{ pairingQrValue }}</span>
            <span v-if="pairingLeftSec > 0" class="inline-block px-2 py-0.5 rounded bg-[var(--bg-surface-1)] text-xs font-mono text-[var(--text-secondary)]">
              {{ pairingLeftSec }}s
            </span>
          </div>
        </div>
        <p v-if="!devices.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
        <div v-for="(d, i) in devices" :key="String(d.id || d.device_id || i)" class="flex items-center justify-between gap-2 rounded-lg bg-[var(--bg-surface-2)] px-3 py-2 text-xs">
          <div class="min-w-0">
            <strong class="block text-[var(--text-primary)] truncate">{{ d.name || d.label || d.id || d.device_id }}</strong>
            <small v-if="d.last_seen_at" class="text-[11px] text-[var(--text-muted)]">{{ new Date(String(d.last_seen_at)).toLocaleString() }}</small>
          </div>
          <DfButton size="xs" variant="danger" @click="revokeDevice(String(d.id || d.device_id), String(d.name || d.id || ''))"><Trash2 class="h-3 w-3" /></DfButton>
        </div>
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex items-center justify-between gap-2">
        <h3 class="text-sm font-semibold">{{ t('settingsHubPrivacyTitle') }}</h3>
        <div class="flex gap-1.5">
          <DfButton size="xs" variant="outline" @click="async () => { hubPrefs = await configApi.hubPreferences().catch(() => null) }">{{ t('refresh') }}</DfButton>
          <DfButton
            size="xs"
            variant="danger"
            :loading="busy"
            @click="async () => { busy = true; try { await configApi.resetHubIdentity(); toast.success(t('settingsSaved')); hubPrefs = await configApi.hubPreferences().catch(() => null) } catch (e) { toast.error(errorMessage(e)) } finally { busy = false } }"
          >
            {{ t('settingsHubResetIdentity') }}
          </DfButton>
        </div>
      </header>
      <div v-if="hubPrefs" class="p-4">
        <pre class="text-[11px] font-mono text-[var(--text-secondary)] overflow-auto max-h-36">{{ JSON.stringify(hubPrefs, null, 2) }}</pre>
      </div>
    </section>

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

  <!-- HONORS WALL & ACTIVATION (Renders Real Plaque & Badges) -->
  <div v-else-if="section === 'honors'" class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-6 text-center space-y-4">
      <Trophy class="h-8 w-8 mx-auto text-[var(--accent-strong)]" />
      <h3 class="df-display text-lg font-bold text-[var(--text-primary)]">{{ t('honorsCabinetTitle') }}</h3>
      <p class="text-xs text-[var(--text-muted)] max-w-md mx-auto">{{ t('honorsCabinetSubtitle') }}</p>
      <div class="flex flex-wrap items-center justify-center gap-2 max-w-md mx-auto pt-1">
        <DfInput v-model="honorToken" :placeholder="t('honorCodePlaceholder')" class="flex-1 min-w-[200px]" @keydown.enter.prevent="activateHonor" />
        <DfButton size="md" variant="primary" :loading="busy" :disabled="!honorToken.trim()" @click="activateHonor">{{ t('activateHonor') }}</DfButton>
      </div>
      <div class="flex items-center justify-center gap-2 pt-1">
        <a
          href="https://diceframe.com/honors"
          target="_blank"
          rel="noopener"
          class="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)]"
        >
          <span>{{ t('honorsOpenWebsiteWall') }}</span>
          <ExternalLink class="h-3.5 w-3.5" />
        </a>
        <DfButton v-if="honorsState?.active || honorBadges.length" size="xs" variant="danger" :loading="busy" @click="clearHonors">{{ t('delete') }}</DfButton>
      </div>
    </section>

    <section v-if="honorBadges.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('honorsCabinetTitle') }} ({{ honorBadges.length }})</h4>
        <label class="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)]">
          <span>{{ t('showHonorsInPlay') }}</span>
          <DfSwitch :model-value="showHonorsInPlay" @update:model-value="toggleShowHonorsInPlay" />
        </label>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
        <button
          v-for="(b, idx) in honorBadges"
          :key="idx"
          type="button"
          class="text-left rounded-xl border border-[var(--accent-border)]/60 bg-[var(--bg-surface-2)] hover:border-[var(--accent-strong)] p-3.5 space-y-1 transition-all cursor-pointer"
          @click="inspectingBadge = typeof b === 'string' ? { name: b } : (b as Record<string, unknown>); badgeFlipped = false; badgeTilt = { x: 0, y: 0 }"
        >
          <strong class="block text-xs font-bold text-[var(--accent-strong)]">
            {{ typeof b === 'string' ? b : String((b as Record<string, unknown>).name || (b as Record<string, unknown>).id || '') }}
          </strong>
          <p v-if="typeof b === 'object' && (b as Record<string, unknown>).description" class="text-[11px] text-[var(--text-muted)]">
            {{ (b as Record<string, unknown>).description }}
          </p>
        </button>
      </div>
    </section>

    <!-- Community Honors Wall -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('honorsWallTitle') }} ({{ filteredHonorsWall.length }})</h4>
        <DfInput v-model="wallSearch" :placeholder="t('search')" class="w-56" />
      </div>
      <p v-if="!filteredHonorsWall.length" class="text-xs text-[var(--text-muted)] py-4 text-center">{{ t('none') }}</p>
      <div v-else class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2.5 max-h-72 overflow-y-auto">
        <article v-for="(entry, i) in filteredHonorsWall.slice(0, 48)" :key="i" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 text-xs">
          <strong class="block text-[var(--text-primary)] truncate">{{ entry.display_name || entry.name || entry.handle || `#${i + 1}` }}</strong>
          <small class="text-[11px] text-[var(--accent-strong)]">{{ entry.tier || entry.title || entry.badge || '' }}</small>
        </article>
      </div>
    </section>

    <!-- Interactive 3D Tilt & Flip Badge Inspector Modal -->
    <DfModal :open="Boolean(inspectingBadge)" :title="String(inspectingBadge?.name || inspectingBadge?.id || t('honorsBadgeDefaultTitle'))" width="max-w-sm" @close="inspectingBadge = null">
      <div v-if="inspectingBadge" class="py-4 flex flex-col items-center gap-4">
        <div
          class="w-56 h-72 rounded-2xl border-2 border-[var(--accent-strong)] bg-gradient-to-br from-[var(--bg-surface-2)] via-[var(--bg-surface-1)] to-[var(--bg-canvas)] p-5 flex flex-col items-center justify-center text-center gap-3 shadow-2xl cursor-pointer transition-transform duration-150"
          :style="{ transform: `perspective(900px) rotateX(${badgeTilt.x}deg) rotateY(${badgeFlipped ? 180 + badgeTilt.y : badgeTilt.y}deg)` }"
          @mousemove="onBadgeMouseMove"
          @mouseleave="badgeTilt = { x: 0, y: 0 }"
          @click="badgeFlipped = !badgeFlipped"
        >
          <Trophy class="h-12 w-12 text-[var(--accent-strong)]" />
          <strong class="df-display text-lg font-bold text-[var(--text-primary)]">{{ inspectingBadge.name || inspectingBadge.id }}</strong>
          <p class="text-xs text-[var(--text-secondary)]">{{ badgeFlipped ? (inspectingBadge.granted_at || t('honorsPlaqueDefaultSubtitle')) : (inspectingBadge.description || t('honorsCabinetSubtitle')) }}</p>
        </div>
        <p class="text-[11px] text-[var(--text-muted)]">{{ t('honorsFlipHint') }}</p>
      </div>
    </DfModal>
  </div>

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
        <a href="https://afdian.com/a/Diceframe" target="_blank" rel="noopener" class="rounded-xl border border-[color-mix(in_srgb,var(--danger)_34%,transparent)] bg-[var(--danger-soft)] p-3.5 hover:brightness-110 transition-all">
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

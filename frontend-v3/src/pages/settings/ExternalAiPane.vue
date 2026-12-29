<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  Check,
  Copy,
  Download,
  Globe,
  KeyRound,
  Plus,
  RefreshCw,
  ShieldCheck,
  Terminal,
  Trash2,
  X,
} from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTabs from '@/components/ui/DfTabs.vue'
import ExternalAiTokenModal from './ExternalAiTokenModal.vue'
import { mcpApi, type McpClientConfigs, type McpTokenCreatePayload, type McpTokenEntry } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { usePageRefresh } from '@/composables'
import { copyToClipboard, downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const { t } = useAppLocale()
const toast = useToastStore()

const loading = ref(false)
const loaded = ref(false)
const loadError = ref('')
const tokens = ref<McpTokenEntry[]>([])
const availableDomains = ref<string[]>([])
const clientConfigs = ref<McpClientConfigs | null>(null)

const createOpen = ref(false)
const creating = ref(false)
const revokingId = ref('')
const skillDownloading = ref(false)

const freshlyIssuedId = ref('')
const freshlyIssuedToken = ref('')
const freshlyIssuedLabel = ref('')
const injectFreshToken = ref(false)
const activeGuideTab = ref('cli')
const copiedKey = ref('')
let copiedTimer: number | null = null
let loadSeq = 0

const guideTabs = computed(() => [
  { id: 'cli', label: t('extAiTabCliSkill'), icon: Terminal },
  { id: 'http', label: t('extAiTabHttpMcp'), icon: Globe },
  { id: 'stdio', label: t('extAiTabStdioBridge'), icon: KeyRound },
])

const visibleDomainCount = computed(() =>
  availableDomains.value.filter(d => !d.startsWith('ruleset-')).length,
)

const activeTokenValue = computed(() =>
  injectFreshToken.value && freshlyIssuedToken.value
    ? freshlyIssuedToken.value
    : '<YOUR_DFMCP_TOKEN>',
)

function replaceTokenPlaceholder(raw: string): string {
  return raw.split('<YOUR_DFMCP_TOKEN>').join(activeTokenValue.value)
}

const endpointUrl = computed(() => {
  const cliOrigin = clientConfigs.value?.cli_and_skill?.env?.DICEFRAME_URL
  if (cliOrigin) return cliOrigin
  return window.location.origin
})

const httpMcpSnippet = computed(() => {
  if (!clientConfigs.value) return ''
  return replaceTokenPlaceholder(JSON.stringify(clientConfigs.value.http_mcp, null, 2))
})

const stdioBridgeSnippet = computed(() => {
  if (!clientConfigs.value) return ''
  return replaceTokenPlaceholder(JSON.stringify(clientConfigs.value.stdio_bridge, null, 2))
})

const cliQuickstartSnippet = computed(() => {
  const cli = clientConfigs.value?.cli_and_skill
  if (!cli) return ''
  const origin = cli.env?.DICEFRAME_URL || window.location.origin
  return [
    `export DICEFRAME_URL="${origin}"`,
    `export DICEFRAME_MCP_TOKEN="${activeTokenValue.value}"`,
    '',
    `# 1. ${t('extAiCliStepSkill')}`,
    cli.fetch_skill_command,
    '',
    `# 2. ${t('extAiCliStepSearch')}`,
    cli.search_command,
  ].join('\n')
})

async function loadData() {
  const seq = ++loadSeq
  loading.value = true
  loadError.value = ''
  try {
    const res = await mcpApi.listTokens()
    if (seq !== loadSeq) return
    tokens.value = res.tokens || []
    availableDomains.value = res.available_domains || []
    clientConfigs.value = res.client_configs || null
    loaded.value = true
  } catch (err) {
    if (seq !== loadSeq) return
    const msg = errorMessage(err)
    loadError.value = msg
    if (loaded.value) toast.error(msg)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function handleCreate(payload: McpTokenCreatePayload) {
  creating.value = true
  try {
    const res = await mcpApi.createToken(payload)
    freshlyIssuedId.value = res.entry.id
    freshlyIssuedToken.value = res.token
    freshlyIssuedLabel.value = res.entry.label
    injectFreshToken.value = false
    tokens.value = [res.entry, ...tokens.value.filter(item => item.id !== res.entry.id)]
    if (res.client_configs) clientConfigs.value = res.client_configs
    createOpen.value = false
    toast.success(t('extAiTokenCreatedToast'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    creating.value = false
  }
}

async function handleRevoke(entry: McpTokenEntry) {
  const ok = await toast.confirm({
    title: t('extAiRevokeConfirmTitle'),
    content: t('extAiRevokeConfirmDesc', { label: entry.label }),
    confirmText: t('extAiRevokeAction'),
    danger: true,
  })
  if (!ok) return
  revokingId.value = entry.id
  try {
    await mcpApi.revokeToken(entry.id)
    tokens.value = tokens.value.filter(item => item.id !== entry.id)
    if (entry.id === freshlyIssuedId.value) dismissFreshToken()
    toast.success(t('extAiTokenRevokedToast'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    revokingId.value = ''
  }
}

async function handleDownloadSkill() {
  if (skillDownloading.value) return
  skillDownloading.value = true
  try {
    const res = await mcpApi.downloadSkill()
    await downloadResponse(res, 'SKILL.md')
    toast.success(t('extAiSkillDownloaded'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    skillDownloading.value = false
  }
}

async function copyText(key: string, text: string) {
  if (!text) return
  const ok = await copyToClipboard(text)
  if (!ok) {
    toast.error(t('extAiCopyFailed'))
    return
  }
  copiedKey.value = key
  toast.success(t('copied'))
  if (copiedTimer) clearTimeout(copiedTimer)
  copiedTimer = window.setTimeout(() => {
    if (copiedKey.value === key) copiedKey.value = ''
    copiedTimer = null
  }, 1800)
}

function dismissFreshToken() {
  freshlyIssuedId.value = ''
  freshlyIssuedToken.value = ''
  freshlyIssuedLabel.value = ''
  injectFreshToken.value = false
}

function formatIso(value: string): string {
  if (!value) return t('extAiNeverUsed')
  const dt = new Date(value)
  return Number.isNaN(dt.getTime()) ? value : dt.toLocaleString()
}

const isDirty = computed(() => false)
const saving = computed(() => false)
defineExpose({ isDirty, saving, save: async () => true, discard: () => {} })

onMounted(() => { void loadData() })
onBeforeUnmount(() => {
  if (copiedTimer) {
    clearTimeout(copiedTimer)
    copiedTimer = null
  }
})
usePageRefresh(loadData)
</script>

<template>
  <DfLoadingState :loading="loading" :loaded="loaded" :error="loadError" variant="form" :count="3" @retry="loadData">
    <div class="space-y-5">
      <!-- Overview & Actions Card -->
      <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
        <div class="flex flex-wrap items-start justify-between gap-4">
          <div class="min-w-0 space-y-1.5">
            <div class="flex flex-wrap items-center gap-2">
              <h2 class="text-base font-semibold text-[var(--text-primary)]">{{ t('extAiOverviewTitle') }}</h2>
              <DfBadge variant="accent" dot>{{ t('extAiStatelessBadge') }}</DfBadge>
              <DfBadge variant="neutral">{{ t('extAiDomainCountBadge', { count: visibleDomainCount }) }}</DfBadge>
            </div>
            <p class="text-sm text-[var(--text-secondary)] leading-relaxed">
              {{ t('extAiOverviewDesc') }}
            </p>
          </div>
          <div class="flex flex-wrap items-center gap-2 shrink-0">
            <DfButton size="sm" variant="outline" :loading="skillDownloading" @click="handleDownloadSkill">
              <Download class="h-3.5 w-3.5" />
              <span>{{ t('extAiDownloadSkill') }}</span>
            </DfButton>
            <DfButton size="sm" variant="primary" @click="createOpen = true">
              <Plus class="h-3.5 w-3.5" />
              <span>{{ t('extAiCreateTokenBtn') }}</span>
            </DfButton>
          </div>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 px-3.5 py-2.5 flex items-center justify-between gap-3">
            <div class="min-w-0">
              <p class="text-xs text-[var(--text-muted)]">{{ t('extAiEndpointLabel') }}</p>
              <code class="text-xs font-mono text-[var(--text-primary)] break-all">{{ endpointUrl }}</code>
            </div>
            <DfButton size="xs" variant="ghost" :aria-label="t('extAiCopyEndpoint')" @click="copyText('endpoint', endpointUrl)">
              <Check v-if="copiedKey === 'endpoint'" class="h-3.5 w-3.5 text-[var(--success)]" />
              <Copy v-else class="h-3.5 w-3.5" />
            </DfButton>
          </div>
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 px-3.5 py-2.5 flex items-center gap-2.5">
            <ShieldCheck class="h-4 w-4 text-[var(--success)] shrink-0" />
            <p class="text-xs text-[var(--text-secondary)] leading-relaxed">
              {{ t('extAiSecurityNote') }}
            </p>
          </div>
        </div>
      </section>

      <!-- One-time Freshly Issued Token Banner -->
      <section
        v-if="freshlyIssuedToken"
        class="rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 p-5 space-y-3"
      >
        <div class="flex items-start justify-between gap-3">
          <div class="space-y-1">
            <p class="text-sm font-semibold text-[var(--accent-strong)]">
              {{ t('extAiFreshTokenTitle', { label: freshlyIssuedLabel }) }}
            </p>
            <p class="text-xs text-[var(--text-secondary)]">{{ t('extAiFreshTokenWarning') }}</p>
          </div>
          <DfButton size="xs" variant="ghost" :aria-label="t('close')" @click="dismissFreshToken">
            <X class="h-3.5 w-3.5" />
          </DfButton>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <div class="flex-1 min-w-[220px]">
            <DfInput :model-value="freshlyIssuedToken" readonly class="font-mono text-xs" />
          </div>
          <DfButton size="md" variant="primary" @click="copyText('fresh', freshlyIssuedToken)">
            <Check v-if="copiedKey === 'fresh'" class="h-4 w-4" />
            <Copy v-else class="h-4 w-4" />
            <span>{{ copiedKey === 'fresh' ? t('copied') : t('extAiCopyToken') }}</span>
          </DfButton>
        </div>
        <div class="flex items-center justify-between gap-3 pt-1">
          <span class="text-xs text-[var(--text-secondary)]">{{ t('extAiFillSnippetsToggle') }}</span>
          <DfSwitch v-model="injectFreshToken" :label="t('extAiFillSnippetsToggle')" />
        </div>
      </section>

      <!-- Scoped Tokens List -->
      <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
        <header class="px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-2">
            <KeyRound class="h-4 w-4 text-[var(--accent-strong)]" />
            <h3 class="text-sm font-semibold text-[var(--text-primary)]">
              {{ t('extAiTokensListTitle') }}
            </h3>
            <DfBadge variant="neutral">{{ tokens.length }}</DfBadge>
          </div>
          <DfButton size="xs" variant="ghost" :loading="loading" @click="loadData">
            <RefreshCw class="h-3.5 w-3.5" />
            <span>{{ t('refresh') }}</span>
          </DfButton>
        </header>

        <div class="p-5">
          <DfEmptyState
            v-if="!tokens.length"
            :icon="KeyRound"
            :title="t('extAiTokensEmptyTitle')"
            :description="t('extAiTokensEmptyDesc')"
          >
            <DfButton size="sm" variant="primary" @click="createOpen = true">
              <Plus class="h-3.5 w-3.5" />
              <span>{{ t('extAiCreateTokenBtn') }}</span>
            </DfButton>
          </DfEmptyState>

          <div v-else class="space-y-3">
            <article
              v-for="entry in tokens"
              :key="entry.id"
              class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
            >
              <div class="min-w-0 space-y-2">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="text-sm font-semibold text-[var(--text-primary)] truncate">{{ entry.label }}</span>
                  <DfBadge :variant="entry.expired ? 'danger' : 'success'" dot>
                    {{ entry.expired ? t('extAiStatusExpired') : t('extAiStatusActive') }}
                  </DfBadge>
                  <DfBadge variant="neutral">read</DfBadge>
                  <DfBadge v-if="entry.allow_write" variant="accent">write</DfBadge>
                  <DfBadge v-if="entry.allow_disclosure" variant="warning">disclosure</DfBadge>
                  <DfBadge v-if="entry.allow_external" variant="info">external</DfBadge>
                  <DfBadge v-if="entry.allow_destructive" variant="danger">destructive</DfBadge>
                </div>

                <div class="flex flex-wrap items-center gap-1.5 text-xs">
                  <span class="text-[var(--text-muted)]">{{ t('extAiDomainsLabel') }}:</span>
                  <DfBadge v-if="!entry.domains.length" variant="neutral">{{ t('extAiDomainsAll') }}</DfBadge>
                  <DfBadge v-for="dom in entry.domains" :key="dom" variant="neutral">
                    <span class="font-mono">{{ dom }}</span>
                  </DfBadge>
                </div>

                <div class="flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--text-muted)]">
                  <span>{{ t('extAiMetaCreated', { time: formatIso(entry.created_at) }) }}</span>
                  <span>{{ t('extAiMetaLastSeen', { time: formatIso(entry.last_seen_at) }) }}</span>
                  <span v-if="entry.expires_at">{{ t('extAiMetaExpires', { time: formatIso(entry.expires_at) }) }}</span>
                </div>
              </div>

              <div class="shrink-0 flex items-center justify-end">
                <DfButton
                  size="xs"
                  variant="danger"
                  :loading="revokingId === entry.id"
                  @click="handleRevoke(entry)"
                >
                  <Trash2 class="h-3.5 w-3.5" />
                  <span>{{ t('extAiRevokeAction') }}</span>
                </DfButton>
              </div>
            </article>
          </div>
        </div>
      </section>

      <!-- Client Integration Snippets (CLI + SKILL.md / HTTP MCP / Stdio Bridge) -->
      <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('extAiGuideTitle') }}</h3>
            <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('extAiGuideSubtitle') }}</p>
          </div>
          <DfTabs v-model="activeGuideTab" :items="guideTabs" size="sm" />
        </div>

        <div v-if="activeGuideTab === 'cli'" class="space-y-3">
          <DfAlert variant="info" :title="t('extAiCliTipTitle')">
            {{ t('extAiCliTipDesc') }}
          </DfAlert>
          <div class="relative rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-4">
            <pre class="text-xs font-mono text-[var(--text-primary)] overflow-x-auto leading-relaxed"><code>{{ cliQuickstartSnippet }}</code></pre>
            <div class="mt-3 flex flex-wrap items-center justify-end gap-2">
              <DfButton size="xs" variant="outline" :loading="skillDownloading" @click="handleDownloadSkill">
                <Download class="h-3.5 w-3.5" />
                <span>{{ t('extAiDownloadSkill') }}</span>
              </DfButton>
              <DfButton size="xs" variant="accent-soft" @click="copyText('cli', cliQuickstartSnippet)">
                <Check v-if="copiedKey === 'cli'" class="h-3.5 w-3.5" />
                <Copy v-else class="h-3.5 w-3.5" />
                <span>{{ copiedKey === 'cli' ? t('copied') : t('extAiCopySnippet') }}</span>
              </DfButton>
            </div>
          </div>
        </div>

        <div v-else-if="activeGuideTab === 'http'" class="space-y-3">
          <DfAlert variant="info" :title="t('extAiHttpTipTitle')">
            {{ t('extAiHttpTipDesc') }}
          </DfAlert>
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-4">
            <pre class="text-xs font-mono text-[var(--text-primary)] overflow-x-auto leading-relaxed"><code>{{ httpMcpSnippet }}</code></pre>
            <div class="mt-3 flex items-center justify-end">
              <DfButton size="xs" variant="accent-soft" @click="copyText('http', httpMcpSnippet)">
                <Check v-if="copiedKey === 'http'" class="h-3.5 w-3.5" />
                <Copy v-else class="h-3.5 w-3.5" />
                <span>{{ copiedKey === 'http' ? t('copied') : t('extAiCopySnippet') }}</span>
              </DfButton>
            </div>
          </div>
        </div>

        <div v-else class="space-y-3">
          <DfAlert variant="info" :title="t('extAiStdioTipTitle')">
            {{ t('extAiStdioTipDesc') }}
          </DfAlert>
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-4">
            <pre class="text-xs font-mono text-[var(--text-primary)] overflow-x-auto leading-relaxed"><code>{{ stdioBridgeSnippet }}</code></pre>
            <div class="mt-3 flex items-center justify-end">
              <DfButton size="xs" variant="accent-soft" @click="copyText('stdio', stdioBridgeSnippet)">
                <Check v-if="copiedKey === 'stdio'" class="h-3.5 w-3.5" />
                <Copy v-else class="h-3.5 w-3.5" />
                <span>{{ copiedKey === 'stdio' ? t('copied') : t('extAiCopySnippet') }}</span>
              </DfButton>
            </div>
          </div>
        </div>
      </section>

      <ExternalAiTokenModal
        :open="createOpen"
        :available-domains="availableDomains"
        :submitting="creating"
        @update:open="createOpen = $event"
        @close="createOpen = false"
        @submit="handleCreate"
      />
    </div>
  </DfLoadingState>
</template>

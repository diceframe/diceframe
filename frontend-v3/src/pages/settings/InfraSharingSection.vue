<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Copy, Eye, RefreshCw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import TunnelStatusCard from '@/components/common/TunnelStatusCard.vue'
import { configApi, systemApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { usePageRefresh } from '@/composables'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

const { t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()

const botToken = ref('')
const tunnelInfo = ref<Record<string, unknown> | null>(null)
const busy = ref(false)

async function loadTunnel() {
  try {
    tunnelInfo.value = await systemApi.tunnelStatus()
  } catch { /* ignore */ }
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

async function refreshTunnelStatus() {
  busy.value = true
  try {
    tunnelInfo.value = await systemApi.tunnelStatus()
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

defineExpose({ saving: busy, save: saveSharing })

onMounted(() => { void loadTunnel() })
usePageRefresh(refreshTunnelStatus)
</script>

<template>
  <!-- SHARING & BOT API -->
  <div class="space-y-4">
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

    <TunnelStatusCard :tunnel-info="tunnelInfo" />
  </div>
</template>

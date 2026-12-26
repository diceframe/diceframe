<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Database, RefreshCw, Zap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import CustomMirrorDisclosure from './CustomMirrorDisclosure.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useInstallTaskStore } from '@/stores/useInstallTaskStore'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { filterModelsByCapability } from '@/utils/providerModels'

const { t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()
const installTasks = useInstallTaskStore()
const DEFAULT_REMOTE_CATALOG_URL = 'https://raw.githubusercontent.com/diceframe/diceframe-models/main/catalog/index.json'
const embeddingModels = ref<Array<Record<string, unknown>>>([])
const embBusy = ref('')
const providers = computed(() => store.config.ai_providers || [])

function modelsFor(providerId: string | undefined, capability: 'embedding', currentValue?: string): string[] {
  const provider = providers.value.find(p => p.id === providerId)
  const filtered = filterModelsByCapability(provider, capability)
  if (currentValue && !filtered.includes(currentValue) && (provider?.models || []).includes(currentValue)) {
    return [currentValue, ...filtered]
  }
  return filtered
}

function embModelId(m: Record<string, unknown>): string {
  return String(m.id || m.model_id || '')
}
function embLabel(m: Record<string, unknown>): string {
  return String(m.label || m.name || m.display_name || embModelId(m))
}
function embInstalled(m: Record<string, unknown>): boolean {
  return m.installed === true || m.status === 'installed'
}
function embActive(m: Record<string, unknown>): boolean {
  const id = embModelId(m)
  return m.active === true || (
    Boolean(store.config.embedding_enabled)
    && String(store.config.embedding_source || '') === 'local'
    && String(store.config.embedding_local_model_id || '') === id
  )
}
function embInstallKey(id: string): string {
  return `embedding-install:${id}`
}
function embInstalling(id: string): boolean {
  return installTasks.isRunning(embInstallKey(id))
}
function embTaskError(id: string): string {
  const task = installTasks.taskFor(embInstallKey(id))
  return task?.state === 'failed' ? task.error : ''
}
function embStatusText(m: Record<string, unknown>): string {
  const id = embModelId(m)
  if (embInstalling(id)) return t('embeddingModelDownloading')
  if (embActive(m)) return t('ready')
  if (embInstalled(m)) return t('embeddingModelStatusInstalled')
  if (m.status === 'invalid') return t('embeddingModelStatusInvalid')
  return t('embeddingAvailable')
}
async function loadEmbeddingModels() {
  try { embeddingModels.value = (await configApi.embeddingModels()).models || store.config.embedding_model_catalog || [] } catch { embeddingModels.value = store.config.embedding_model_catalog || [] }
}
async function refreshEmbeddingCatalog() {
  embBusy.value = 'refresh'
  try {
    await configApi.refreshEmbeddingCatalog(DEFAULT_REMOTE_CATALOG_URL)
    await loadEmbeddingModels()
    toast.success(t('settingsEmbedRefresh'))
  } catch (e) {
    toast.error(errorMessage(e))
  } finally {
    if (embBusy.value === 'refresh') embBusy.value = ''
  }
}
async function installOrActivateEmb(m: Record<string, unknown>) {
  const id = embModelId(m); if (!id) return
  if (embInstalled(m)) {
    const busyKey = `activate:${id}`
    if (embBusy.value === busyKey) return
    embBusy.value = busyKey
    try {
      let expectedRevision = String(store.config.embedding_config_revision || '')
      if (!expectedRevision) {
        await store.load()
        expectedRevision = String(store.config.embedding_config_revision || '')
      }
      if (!expectedRevision) {
        toast.error(t('providerBackendOutdated'))
        return
      }
      await configApi.activateEmbedding(id, expectedRevision)
      await Promise.all([store.load(), loadEmbeddingModels()])
      toast.success(t('settingsSaved'))
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      if (embBusy.value === busyKey) embBusy.value = ''
    }
    return
  }
  const key = embInstallKey(id)
  if (installTasks.isRunning(key)) return
  try {
    await installTasks.start(key, { kind: 'embedding-install', id, label: embLabel(m) }, () => configApi.installEmbedding(id, String(store.config.embedding_custom_mirror_url || '')))
    await loadEmbeddingModels()
    toast.success(t('settingsSaved'))
  } catch (err) {
    await loadEmbeddingModels()
    toast.error(errorMessage(err))
  }
}
async function uninstallEmbeddingModel(m: Record<string, unknown>) {
  const id = embModelId(m)
  if (!id || embInstalling(id) || !embInstalled(m)) return
  const busyKey = `uninstall:${id}`
  embBusy.value = busyKey
  try {
    await configApi.uninstallEmbedding(id)
    await loadEmbeddingModels()
    toast.success(t('deleted'))
  } catch (e) {
    toast.error(errorMessage(e))
  } finally {
    if (embBusy.value === busyKey) embBusy.value = ''
  }
}
async function testEmbedding() {
  const config = store.config
  const local = config.embedding_source === 'local'
  const providerId = config.embedding_provider_ref
  const model = config.embedding_model?.trim()
  if (!local) {
    if (!providerId || !providers.value.some(p => p.id === providerId)) {
      toast.error(t('modelRoutingChooseProvider'))
      return
    }
    if (!model) {
      toast.error(t('modelRoutingChooseModel'))
      return
    }
  }
  embBusy.value = 'test'
  try {
    const res = await configApi.test('embedding', local
      ? { embedding_source: 'local', embedding_local_model_id: config.embedding_local_model_id }
      : { embedding_source: 'external', provider_id: providerId, model })
    if (res.ok) toast.success(res.message || t('testSucceeded')); else toast.error(res.error || res.message || t('testFailed'))
  } catch (err) { toast.error(errorMessage(err)) } finally { if (embBusy.value === 'test') embBusy.value = '' }
}
async function rebuildEmbedding() {
  embBusy.value = 'rebuild'
  try { await configApi.rebuildEmbedding(); toast.success(t('rebuildVectorIndex')) } catch (err) { toast.error(errorMessage(err)) } finally { if (embBusy.value === 'rebuild') embBusy.value = '' }
}

onMounted(() => { void loadEmbeddingModels() })
watch(() => installTasks.completionTick, () => { void loadEmbeddingModels() })
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
    <header class="px-4 py-3 flex flex-wrap items-center justify-between gap-3">
      <span class="inline-flex items-center gap-2 text-sm font-semibold">
        <Database class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>{{ t('localEmbeddingTitle') }}</span>
      </span>
      <div class="flex items-center gap-2">
        <DfButton
          size="xs"
          variant="outline"
          :loading="embBusy === 'refresh'"
          @click="refreshEmbeddingCatalog"
        >
          <span>{{ t('settingsEmbedRefresh') }}</span>
        </DfButton>
        <DfButton size="xs" variant="outline" :loading="embBusy === 'test'" @click="testEmbedding"><Zap class="h-3.5 w-3.5" /><span>{{ t('testConnection') }}</span></DfButton>
        <DfButton size="xs" variant="outline" :loading="embBusy === 'rebuild'" @click="rebuildEmbedding"><RefreshCw class="h-3.5 w-3.5" /><span>{{ t('rebuildVectorIndex') }}</span></DfButton>
        <DfSwitch :model-value="Boolean(store.config.embedding_enabled)" @update:model-value="store.config.embedding_enabled = $event" />
      </div>
    </header>
    <div v-if="store.config.embedding_enabled" class="p-4 space-y-3">
      <div class="grid grid-cols-1 md:grid-cols-4 gap-3">
        <DfSelect v-model="store.config.embedding_source" size="sm">
          <option value="external">{{ t('embeddingExternal') }}</option>
          <option value="local">{{ t('embeddingLocal') }}</option>
        </DfSelect>
        <DfSelect v-if="store.config.embedding_source !== 'local'" v-model="store.config.embedding_provider_ref" size="sm">
          <option value="">{{ t('modelRoutingChooseProvider') }}</option>
          <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
        </DfSelect>
        <DfSelect v-if="store.config.embedding_source !== 'local'" v-model="store.config.embedding_model" size="sm">
          <option value="">{{ t('modelRoutingChooseModel') }}</option>
          <option v-for="m in modelsFor(store.config.embedding_provider_ref, 'embedding', store.config.embedding_model)" :key="m" :value="m">{{ m }}</option>
        </DfSelect>
        <DfInput
          type="number"
          :placeholder="t('embeddingMaxInputPlaceholder')"
          :model-value="Number(store.config.embedding_max_input || 0)"
          @update:model-value="store.config.embedding_max_input = Number($event) || 0"
        />
      </div>

      <CustomMirrorDisclosure v-if="store.config.embedding_source === 'local'" v-model="store.config.embedding_custom_mirror_url" />

      <div v-if="embeddingModels.length" class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        <div v-for="m in embeddingModels" :key="String(m.id || m.model_id)" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 p-3 flex items-center justify-between gap-2">
          <div class="min-w-0 flex-1">
            <strong class="block text-xs font-semibold text-[var(--text-primary)] truncate">{{ embLabel(m) }}</strong>
            <span class="text-[11px] text-[var(--text-muted)]">{{ embStatusText(m) }}</span>
            <p v-if="embTaskError(embModelId(m))" class="mt-1 text-[11px] text-[var(--danger)]">{{ embTaskError(embModelId(m)) }}</p>
            <p v-else-if="m.status === 'invalid' && m.error" class="mt-1 text-[11px] text-[var(--danger)]">{{ m.error }}</p>
            <DfProgressBar v-if="embInstalling(embModelId(m))" class="mt-1.5" :label="t('embeddingModelDownloading')" />
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <DfButton
              size="xs"
              :variant="embActive(m) ? 'accent-soft' : 'outline'"
              :loading="embInstalled(m) ? embBusy === `activate:${embModelId(m)}` : embInstalling(embModelId(m))"
              :disabled="embInstalling(embModelId(m)) || embBusy === `uninstall:${embModelId(m)}`"
              @click="installOrActivateEmb(m)"
            >
              {{ embActive(m) ? t('ready') : embInstalled(m) ? t('embeddingModelEnable') : t('install') }}
            </DfButton>
            <DfButton
              v-if="embInstalled(m) && !embActive(m)"
              size="xs"
              variant="danger"
              :loading="embBusy === `uninstall:${embModelId(m)}`"
              :disabled="embInstalling(embModelId(m))"
              @click="uninstallEmbeddingModel(m)"
            >
              {{ t('settingsEmbedUninstall') }}
            </DfButton>
          </div>
        </div>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)]">{{ t('embeddingCatalogEmpty') }}</p>
      <details v-if="store.config.embedding_source === 'local'" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 px-3.5 py-2.5 text-xs">
        <summary class="cursor-pointer select-none font-medium text-[var(--text-secondary)]">{{ t('embeddingOfflineImportTitle') }}</summary>
        <p class="mt-1.5 text-[11px] leading-relaxed text-[var(--text-muted)]">{{ t('embeddingOfflineImportHint') }}</p>
      </details>
    </div>
  </section>
</template>

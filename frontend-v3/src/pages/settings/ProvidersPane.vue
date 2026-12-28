<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { CheckCircle2, CloudDownload, Eye, EyeOff, Play, Plus, Search, Server, Trash2, Zap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import ApiKeyGuideDrawer from '@/pages/overview/ApiKeyGuideDrawer.vue'
import ProviderCatalogModal from './ProviderCatalogModal.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { AiProvider } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { filterModelsByCapability, findProviderDependencies, MODEL_CAPABILITIES, providerTestTarget } from '@/utils/providerModels'
import { SETTINGS_PROVIDER_PRESETS as PRESETS, type ProviderPreset } from '@/utils/providerPresets'
import { isProvidersDirty } from './settingsDirty'

const router = useRouter()
const { t } = useAppLocale()
const gamesStore = useGamesStore()
const store = useSettingsStore()
const toast = useToastStore()

const drafts = ref<AiProvider[]>([])
const secrets = ref<Record<string, string>>({})
const activeId = ref('')
const search = ref('')
const fetchedModels = ref<Record<string, string[]>>({})
const catalogOpen = ref(false)
const customModel = ref('')
const primaryModelDraft = ref('')
const fetching = ref(false)
const testing = ref(false)
const saving = ref(false)
const showSecret = ref(false)
const showFirstStartCta = ref(false)
const testMsg = ref<{ ok: boolean; text: string } | null>(null)
const activePresetMeta = computed(() => {
  const cur = activeProvider.value
  if (!cur) return null
  return PRESETS.find(p => cur.id === p.id || cur.id.startsWith(`${p.id}_`) || (p.baseUrl && cur.base_url.startsWith(p.baseUrl))) || null
})

function syncFromConfig() {
  drafts.value = (store.config.ai_providers || []).map(p => ({
    ...p,
    models: [...(p.models || [])],
    model_capabilities: { ...(p.model_capabilities || {}) },
  }))
  if (!activeId.value || !drafts.value.some(p => p.id === activeId.value)) {
    activeId.value = drafts.value[0]?.id || ''
  }
}

watch(() => store.config.ai_providers, syncFromConfig, { immediate: true })

const filteredDrafts = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return drafts.value
  return drafts.value.filter(p => `${p.name} ${p.base_url} ${p.id}`.toLowerCase().includes(q))
})

const activeProvider = computed(() => drafts.value.find(p => p.id === activeId.value) || null)

const activeChatModels = computed(() => filterModelsByCapability(activeProvider.value, 'chat'))
const catalogModels = computed(() => {
  const p = activeProvider.value
  if (!p) return []
  return [...new Set([...(fetchedModels.value[p.id] || []), ...p.models])]
})

watch([activeProvider, activeChatModels], ([p, chatModels]) => {
  if (!p) { primaryModelDraft.value = ''; return }
  if (primaryModelDraft.value && chatModels.includes(primaryModelDraft.value)) return
  if (store.config.llm_provider_ref === p.id && store.config.model && chatModels.includes(store.config.model)) {
    primaryModelDraft.value = store.config.model
    return
  }
  primaryModelDraft.value = chatModels[0] || ''
}, { immediate: true })

function addProvider(preset?: ProviderPreset) {
  const baseId = preset ? preset.id : `provider_${Date.now().toString(36)}`
  const id = drafts.value.some(p => p.id === baseId) ? `${baseId}_${Date.now().toString(36).slice(-3)}` : baseId
  drafts.value.push({
    id,
    name: preset?.name || t('providerNamePlaceholder'),
    base_url: preset?.baseUrl || '',
    api_format: preset?.format || 'openai',
    models: [],
    model_capabilities: {},
  })
  activeId.value = id
  testMsg.value = null
}

async function removeActive() {
  if (!activeProvider.value) return
  const target = activeProvider.value
  const deps = findProviderDependencies(store.config, target.id)
  const roleSummary = deps.map(d => t(d.roleLabelKey)).join(', ')
  const content = deps.length
    ? `${target.name || target.id}\n${t('providerDeleteDepsWarning', { roles: roleSummary })}`
    : (target.name || target.id)
  const ok = await toast.confirm({ title: t('providerRemove'), content, danger: true })
  if (!ok) return
  delete secrets.value[target.id]
  const idx = drafts.value.findIndex(p => p.id === target.id)
  if (idx >= 0) drafts.value.splice(idx, 1)
  activeId.value = drafts.value[0]?.id || ''
}

function toggleModel(model: string) {
  if (!activeProvider.value) return
  const list = activeProvider.value.models
  const i = list.indexOf(model)
  if (i >= 0) {
    list.splice(i, 1)
    if (activeProvider.value.model_capabilities) delete activeProvider.value.model_capabilities[model]
  } else {
    list.push(model)
  }
}

function addAllCatalogModels(models: string[]) {
  if (!activeProvider.value) return
  activeProvider.value.models = [...new Set([...activeProvider.value.models, ...models])]
}

function addCustomModel(value?: string) {
  const m = (value ?? customModel.value).trim()
  if (!m || !activeProvider.value) return
  if (!activeProvider.value.models.includes(m)) activeProvider.value.models.push(m)
  const id = activeProvider.value.id
  fetchedModels.value[id] = [...new Set([...(fetchedModels.value[id] || []), m])]
  if (value === undefined) customModel.value = ''
}

function setModelCap(model: string, cap: string) {
  if (!activeProvider.value) return
  if (!activeProvider.value.model_capabilities) activeProvider.value.model_capabilities = {}
  if (cap === 'auto') delete activeProvider.value.model_capabilities[model]
  else activeProvider.value.model_capabilities[model] = cap
}

async function openCatalog() {
  const p = activeProvider.value
  if (!p) return
  catalogOpen.value = true
  if (!fetchedModels.value[p.id]?.length && p.base_url.trim()) {
    await fetchModels()
  }
}

async function fetchModels() {
  const p = activeProvider.value
  if (!p) return
  fetching.value = true
  try {
    const res = await configApi.fetchProviderModels({
      provider_id: p.id,
      base_url: p.base_url,
      api_format: p.api_format,
      api_key: secrets.value[p.id] || undefined,
    })
    const list = (res.models || []).map(m => String(m).trim()).filter(Boolean)
    fetchedModels.value[p.id] = [...new Set([...p.models, ...list])]
    if (!list.length) {
      toast.info(t('modelPickerEmpty'))
    } else {
      toast.success(t('providerModelsFetched', { count: list.length }))
      catalogOpen.value = true
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    fetching.value = false
  }
}

async function testConnection() {
  const p = activeProvider.value
  if (!p) return
  const target = providerTestTarget(p, primaryModelDraft.value)
  if (!target.model) { testMsg.value = { ok: false, text: t(target.imageOnly ? 'testConnectionImageOnly' : 'testConnectionNoChatModel') }; return }
  testing.value = true
  testMsg.value = null
  try {
    const res = await store.testProvider({
      provider_id: p.id,
      base_url: p.base_url,
      api_format: p.api_format,
      api_key: secrets.value[p.id] || undefined,
      model: target.model,
    })
    testMsg.value = { ok: res.ok, text: res.message || res.error || (res.ok ? t('testSucceeded') : t('testFailed')) }
  } catch (err) {
    testMsg.value = { ok: false, text: errorMessage(err) }
  } finally {
    testing.value = false
  }
}

async function saveAll(setAsMain = false): Promise<boolean> {
  const wasUnconfigured = !store.hasConfiguredProvider
  saving.value = true
  try {
    const patch: Record<string, unknown> = {
      ai_providers: drafts.value.map(p => ({
        id: p.id,
        name: p.name.trim() || p.id,
        base_url: p.base_url.trim(),
        api_format: p.api_format || 'openai',
        models: p.models,
        model_capabilities: p.model_capabilities || {},
      })),
    }
    for (const [id, key] of Object.entries(secrets.value)) {
      if (key.trim()) patch[`ai_provider_key_${id}`] = key.trim()
    }
    if (setAsMain && activeProvider.value) {
      const chosen = primaryModelDraft.value
      if (!chosen || !activeChatModels.value.includes(chosen)) {
        toast.warning(t('modelRoutingChooseModel'))
        return false
      }
      patch.llm_provider_ref = activeProvider.value.id
      patch.model = chosen
      patch.model_reasoning_effort = ''
    } else if (wasUnconfigured && activeProvider.value && activeChatModels.value.length && !store.config.llm_provider_ref) {
      patch.llm_provider_ref = activeProvider.value.id
      patch.model = primaryModelDraft.value || activeChatModels.value[0]
    }
    await store.savePatch(patch)
    secrets.value = {}
    toast.success(t('settingsSaved'))
    if (wasUnconfigured && gamesStore.games.length === 0) showFirstStartCta.value = true
    return true
  } catch (err) {
    toast.error(errorMessage(err))
    return false
  } finally {
    saving.value = false
  }
}

const isDirty = computed(() => store.loaded && isProvidersDirty(drafts.value, store.savedConfig.ai_providers, secrets.value))

function discard() {
  secrets.value = {}
  syncFromConfig()
}

defineExpose({
  isDirty,
  saving,
  save: () => saveAll(false),
  discard,
})
</script>

<template>
  <div class="space-y-4">
    <!-- Quick Preset Chips (Live models fetched on demand, no hardcoded stale model names) -->
    <div class="flex flex-wrap items-center gap-1.5">
      <span class="text-xs text-[var(--text-muted)] mr-1">{{ t('providerAdd') }}:</span>
      <button
        v-for="preset in PRESETS"
        :key="preset.id"
        type="button"
        class="h-7 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-xs text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)] cursor-pointer"
        @click="addProvider(preset)"
      >
        + {{ preset.name }}
      </button>
    </div>

    <!-- Split Provider Workbench -->
    <div class="grid grid-cols-1 lg:grid-cols-[232px_minmax(0,1fr)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] overflow-hidden min-h-[460px]">
      <!-- Left Provider List -->
      <aside class="border-b lg:border-b-0 lg:border-r border-[var(--border-subtle)] bg-[var(--bg-canvas)]/35 p-3 flex flex-col gap-2.5">
        <div class="relative">
          <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
          <input
            v-model="search"
            type="text"
            :placeholder="t('providerSearch')"
            class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)]"
          />
        </div>

        <div class="flex lg:flex-col gap-1.5 lg:gap-1 overflow-x-auto lg:overflow-x-visible lg:overflow-y-auto df-no-scrollbar pb-1 lg:pb-0 lg:flex-1 lg:min-h-0">
          <button
            v-for="p in filteredDrafts"
            :key="p.id"
            type="button"
            class="shrink-0 lg:shrink lg:w-full flex items-center gap-2 lg:gap-2.5 px-2.5 py-2 rounded-lg text-left transition-colors cursor-pointer border"
            :class="activeId === p.id
              ? 'bg-[var(--bg-surface-2)] border-[var(--accent-border)] text-[var(--text-primary)]'
              : 'border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'"
            @click="activeId = p.id; testMsg = null"
          >
            <span class="h-7 w-7 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--accent-strong)] font-bold text-xs grid place-items-center shrink-0">
              {{ (p.name || p.id).slice(0, 1).toUpperCase() }}
            </span>
            <span class="min-w-0 lg:flex-1">
              <strong class="block text-[12.5px] font-semibold truncate">{{ p.name || p.id }}</strong>
              <small class="block text-[11px] text-[var(--text-muted)]">{{ t('providerCatalogCount', { count: p.models.length }) }}</small>
            </span>
            <span
              class="h-2 w-2 rounded-full shrink-0"
              :class="p.base_url && (p.configured || secrets[p.id]) ? 'bg-[var(--success)]' : 'bg-[var(--border-strong)]'"
            />
          </button>
        </div>

        <DfButton size="sm" variant="outline" class="w-full mt-auto shrink-0" @click="addProvider()">
          <Plus class="h-3.5 w-3.5" />
          <span>{{ t('providerAdd') }}</span>
        </DfButton>
      </aside>

      <!-- Right Provider Editor -->
      <div v-if="activeProvider" class="p-5 space-y-5 min-w-0">
        <div class="flex flex-wrap items-center justify-between gap-3 pb-3.5 border-b border-[var(--border-subtle)]">
          <div class="min-w-0">
            <h3 class="text-[15px] font-bold text-[var(--text-primary)] truncate">{{ activeProvider.name || activeProvider.id }}</h3>
            <p class="text-xs text-[var(--text-muted)] font-mono truncate">{{ activeProvider.base_url || activeProvider.id }}</p>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <span
              v-if="activeProvider.base_url && (activeProvider.configured || secrets[activeProvider.id])"
              class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[var(--success-soft)] text-[var(--success)] text-xs font-medium"
            >
              <CheckCircle2 class="h-3.5 w-3.5" />
              {{ t('providerConnectReady') }}
            </span>
            <span
              v-if="store.config.llm_provider_ref === activeProvider.id"
              class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--accent-strong)] text-xs font-medium"
            >
              {{ t('modelRoleMain') }}
            </span>
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('providerName') }}</label>
            <DfInput v-model="activeProvider.name" :placeholder="t('providerNamePlaceholder')" />
          </div>
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('apiFormat') }}</label>
            <DfSelect v-model="activeProvider.api_format" size="md">
              <option value="openai">{{ t('apiFormatOpenAI') }}</option>
              <option value="anthropic">Anthropic</option>
            </DfSelect>
          </div>
          <div class="sm:col-span-2 space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('baseUrlLabel') }}</label>
            <DfInput v-model="activeProvider.base_url" placeholder="https://api.example.com/v1" />
          </div>
          <div class="sm:col-span-2 space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('apiKeyLabel') }}</label>
            <div class="relative">
              <DfInput
                v-model="secrets[activeProvider.id]"
                :type="showSecret ? 'text' : 'password'"
                :placeholder="activeProvider.masked ? t('secretConfiguredPlaceholder', { masked: activeProvider.masked }) : 'sk-...'"
                class="pr-10"
              />
              <button
                type="button"
                class="absolute right-2.5 top-1/2 -translate-y-1/2 h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" :aria-label="showSecret ? t('hideSecret') : t('showSecret')"
                @click="showSecret = !showSecret"
              >
                <EyeOff v-if="showSecret" class="h-3.5 w-3.5" />
                <Eye v-else class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
          <div class="sm:col-span-2">
            <ApiKeyGuideDrawer :provider-id="activePresetMeta?.id || activeProvider.id" :provider-name="activePresetMeta?.name || activeProvider.name" :console-url="activePresetMeta?.consoleUrl" :is-local="Boolean(activePresetMeta?.local)" :default-open="!store.hasConfiguredProvider" />
          </div>
        </div>

        <!-- Models Section -->
        <div class="space-y-2.5 pt-3 border-t border-[var(--border-subtle)]">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h4 class="text-[13px] font-semibold text-[var(--text-primary)]">{{ t('providerModels') }}</h4>
              <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('providerModelsHint') }}</p>
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <DfButton size="xs" variant="outline" @click="openCatalog">
                <Search class="h-3.5 w-3.5" /><span>{{ t('providerSelectModels') }}</span>
              </DfButton>
              <DfButton size="xs" :loading="fetching" @click="fetchModels">
                <CloudDownload class="h-3.5 w-3.5" /><span>{{ t('providerRefreshCatalog') }}</span>
              </DfButton>
            </div>
          </div>

          <div class="flex gap-2">
            <DfInput v-model="customModel" :placeholder="t('providerModelPlaceholder')" @keydown.enter.prevent="addCustomModel()" />
            <DfButton size="sm" @click="addCustomModel()">{{ t('providerAddModel') }}</DfButton>
          </div>

          <!-- Selected Models with Per-Model Capability Override -->
          <div v-if="activeProvider.models.length" class="space-y-1.5 lg:max-h-56 lg:overflow-y-auto pr-1">
            <div
              v-for="m in activeProvider.models"
              :key="m"
              class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 px-2.5 py-2 sm:py-1.5 rounded-lg bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] text-xs"
            >
              <span class="font-mono text-[var(--text-primary)] truncate sm:flex-1">{{ m }}</span>
              <div class="flex items-center justify-between sm:justify-end gap-1.5 shrink-0">
                <select
                  :value="activeProvider.model_capabilities?.[m] || 'auto'"
                  class="h-8 sm:h-7 flex-1 sm:flex-none rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-[11px] text-[var(--text-secondary)] outline-none"
                  @change="setModelCap(m, ($event.target as HTMLSelectElement).value)"
                >
                  <option value="auto">{{ t('modelCapabilityAuto') }}</option>
                  <option v-for="cap in MODEL_CAPABILITIES" :key="cap" :value="cap">{{ t(`modelCapability${cap.charAt(0).toUpperCase()}${cap.slice(1)}`) }}</option>
                </select>
                <button type="button" class="h-8 w-8 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] hover:bg-[var(--danger-soft)]/50 cursor-pointer shrink-0" :aria-label="t('delete')" @click="toggleModel(m)">×</button>
              </div>
            </div>
          </div>
        </div>

        <div v-if="showFirstStartCta && gamesStore.games.length === 0" class="rounded-xl border border-[color-mix(in_srgb,var(--success)_40%,transparent)] bg-[var(--success-soft)] px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span class="inline-flex items-center gap-2 font-medium text-[var(--success)]"><CheckCircle2 class="h-4 w-4 shrink-0" /><span>{{ t('quickAiSavedReady') }}</span></span>
          <DfButton size="xs" variant="primary" @click="router.push('/create')"><Play class="h-3.5 w-3.5" /><span>{{ t('startFirstAdventureCta') }}</span></DfButton>
        </div>

        <p
          v-if="testMsg"
          class="rounded-lg px-3 py-2 text-xs border"
          :class="testMsg.ok
            ? 'bg-[var(--success-soft)] border-[color-mix(in_srgb,var(--success)_35%,transparent)] text-[var(--success)]'
            : 'bg-[var(--danger-soft)] border-[color-mix(in_srgb,var(--danger)_35%,transparent)] text-[var(--danger)]'"
        >
          {{ testMsg.text }}
        </p>

        <!-- Footer Actions -->
        <div class="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-[var(--border-subtle)]">
          <div class="flex flex-wrap items-center gap-2">
            <DfButton size="sm" :loading="testing" @click="testConnection">
              <Zap class="h-3.5 w-3.5" />
              <span>{{ t('testConnection') }}</span>
            </DfButton>
            <DfButton size="sm" variant="primary" :loading="saving" @click="saveAll(false)">
              {{ t('providerSave') }}
            </DfButton>
            <div v-if="activeChatModels.length" class="flex flex-wrap items-center gap-1.5 w-full sm:w-auto">
              <DfSelect v-model="primaryModelDraft" size="xs" class="flex-1 min-w-0 sm:flex-none sm:w-44">
                <option v-for="m in activeChatModels" :key="m" :value="m">{{ m }}</option>
              </DfSelect>
              <DfButton size="sm" variant="outline" :loading="saving" :disabled="!primaryModelDraft" @click="saveAll(true)">
                {{ t('providerSetMain') }}
              </DfButton>
            </div>
          </div>
          <DfButton size="sm" variant="danger" @click="removeActive">
            <Trash2 class="h-3.5 w-3.5" />
            <span>{{ t('providerRemove') }}</span>
          </DfButton>
        </div>
      </div>

      <div v-else class="grid place-items-center p-10 text-center">
        <div class="space-y-3">
          <Server class="h-8 w-8 mx-auto text-[var(--text-muted)]" />
          <p class="text-sm font-semibold text-[var(--text-primary)]">{{ t('providerEmptyTitle') }}</p>
          <p class="text-xs text-[var(--text-muted)]">{{ t('providerEmptyHint') }}</p>
          <DfButton variant="primary" size="sm" @click="addProvider()">{{ t('providerAdd') }}</DfButton>
        </div>
      </div>
    </div>

    <ProviderCatalogModal
      :open="catalogOpen"
      :provider="activeProvider"
      :models="catalogModels"
      :loading="fetching"
      @close="catalogOpen = false"
      @refresh="fetchModels"
      @toggle="toggleModel"
      @add-custom="addCustomModel"
      @add-all="addAllCatalogModels"
    />
  </div>
</template>

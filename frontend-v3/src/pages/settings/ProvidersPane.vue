<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { CheckCircle2, CloudDownload, Eye, EyeOff, Plus, Search, Server, Trash2, Zap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { AiProvider } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

const { t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()

interface ProviderPreset {
  id: string
  name: string
  baseUrl: string
  format: 'openai' | 'anthropic'
  local?: boolean
}

const PRESETS: ProviderPreset[] = [
  { id: 'deepseek', name: 'DeepSeek', baseUrl: 'https://api.deepseek.com/v1', format: 'openai' },
  { id: 'openai', name: 'OpenAI', baseUrl: 'https://api.openai.com/v1', format: 'openai' },
  { id: 'anthropic', name: 'Anthropic', baseUrl: 'https://api.anthropic.com', format: 'anthropic' },
  { id: 'siliconflow', name: 'SiliconFlow', baseUrl: 'https://api.siliconflow.cn/v1', format: 'openai' },
  { id: 'zhipu', name: 'Zhipu AI', baseUrl: 'https://open.bigmodel.cn/api/paas/v4', format: 'openai' },
  { id: 'ollama', name: 'Ollama', baseUrl: 'http://127.0.0.1:11434/v1', format: 'openai', local: true },
]

const drafts = ref<AiProvider[]>([])
const secrets = ref<Record<string, string>>({})
const activeId = ref('')
const search = ref('')
const fetchedModels = ref<string[]>([])
const customModel = ref('')
const fetching = ref(false)
const testing = ref(false)
const saving = ref(false)
const showSecret = ref(false)
const testMsg = ref<{ ok: boolean; text: string } | null>(null)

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
  fetchedModels.value = []
  testMsg.value = null
}

async function removeActive() {
  if (!activeProvider.value) return
  const target = activeProvider.value
  const ok = await toast.confirm({ title: t('delete'), content: target.name || target.id, danger: true })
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
  if (i >= 0) list.splice(i, 1)
  else list.push(model)
}

function addCustomModel() {
  const m = customModel.value.trim()
  if (!m || !activeProvider.value) return
  if (!activeProvider.value.models.includes(m)) activeProvider.value.models.push(m)
  customModel.value = ''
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
    fetchedModels.value = res.models || []
    if (!fetchedModels.value.length) toast.info(t('modelPickerEmpty'))
    else toast.success(`${fetchedModels.value.length}`)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    fetching.value = false
  }
}

async function testConnection() {
  const p = activeProvider.value
  if (!p) return
  testing.value = true
  testMsg.value = null
  try {
    const res = await configApi.testProvider({
      provider_id: p.id,
      base_url: p.base_url,
      api_format: p.api_format,
      api_key: secrets.value[p.id] || undefined,
      model: p.models[0] || store.config.model || '',
    })
    testMsg.value = { ok: res.ok, text: res.message || res.error || (res.ok ? t('testSucceeded') : t('testFailed')) }
  } catch (err) {
    testMsg.value = { ok: false, text: errorMessage(err) }
  } finally {
    testing.value = false
  }
}

async function saveAll(setAsMain = false) {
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
      if (!activeProvider.value.models.length) {
        toast.warning(t('modelRoutingChooseModel'))
        return
      }
      patch.llm_provider_ref = activeProvider.value.id
      patch.model = activeProvider.value.models[0]
    }
    await store.savePatch(patch)
    secrets.value = {}
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}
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

        <div class="flex-1 space-y-1 overflow-y-auto max-h-[360px]">
          <button
            v-for="p in filteredDrafts"
            :key="p.id"
            type="button"
            class="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left transition-colors cursor-pointer border"
            :class="activeId === p.id
              ? 'bg-[var(--bg-surface-2)] border-[var(--accent-border)] text-[var(--text-primary)]'
              : 'border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'"
            @click="activeId = p.id; fetchedModels = []; testMsg = null"
          >
            <span class="h-7 w-7 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--accent-strong)] font-bold text-xs grid place-items-center shrink-0">
              {{ (p.name || p.id).slice(0, 1).toUpperCase() }}
            </span>
            <span class="min-w-0 flex-1">
              <strong class="block text-[12.5px] font-semibold truncate">{{ p.name || p.id }}</strong>
              <small class="block text-[11px] text-[var(--text-muted)]">{{ t('providerCatalogCount', { count: p.models.length }) }}</small>
            </span>
            <span
              class="h-2 w-2 rounded-full shrink-0"
              :class="p.base_url && (p.configured || secrets[p.id]) ? 'bg-[var(--success)]' : 'bg-[var(--border-strong)]'"
            />
          </button>
        </div>

        <DfButton size="sm" variant="outline" class="w-full" @click="addProvider()">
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
                class="absolute right-2.5 top-1/2 -translate-y-1/2 h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
                @click="showSecret = !showSecret"
              >
                <EyeOff v-if="showSecret" class="h-3.5 w-3.5" />
                <Eye v-else class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>

        <!-- Models Section -->
        <div class="space-y-2.5 pt-3 border-t border-[var(--border-subtle)]">
          <div class="flex items-center justify-between gap-2">
            <div>
              <h4 class="text-[13px] font-semibold text-[var(--text-primary)]">{{ t('providerModels') }}</h4>
              <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('providerModelsHint') }}</p>
            </div>
            <DfButton size="xs" :loading="fetching" @click="fetchModels">
              <CloudDownload class="h-3.5 w-3.5" />
              <span>{{ t('providerRefreshCatalog') }}</span>
            </DfButton>
          </div>

          <div class="flex gap-2">
            <DfInput v-model="customModel" :placeholder="t('providerModelPlaceholder')" @keydown.enter.prevent="addCustomModel" />
            <DfButton size="sm" @click="addCustomModel">{{ t('providerAddModel') }}</DfButton>
          </div>

          <!-- Selected Models -->
          <div v-if="activeProvider.models.length" class="flex flex-wrap gap-1.5">
            <span
              v-for="m in activeProvider.models"
              :key="m"
              class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent-border)] text-xs font-mono text-[var(--accent-strong)]"
            >
              <span>{{ m }}</span>
              <button type="button" class="hover:text-[var(--danger)] cursor-pointer" @click="toggleModel(m)">×</button>
            </span>
          </div>

          <!-- Live Fetched Model Picker -->
          <div v-if="fetchedModels.length" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 max-h-44 overflow-y-auto flex flex-wrap gap-1.5">
            <button
              v-for="m in fetchedModels"
              :key="m"
              type="button"
              class="px-2 py-1 rounded-md text-[11.5px] font-mono border cursor-pointer transition-colors"
              :class="activeProvider.models.includes(m)
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
              @click="toggleModel(m)"
            >
              {{ activeProvider.models.includes(m) ? '✓ ' : '+ ' }}{{ m }}
            </button>
          </div>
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
            <DfButton size="sm" variant="outline" :loading="saving" @click="saveAll(true)">
              {{ t('saveAction') }} · {{ t('modelRoleMain') }}
            </DfButton>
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
  </div>
</template>

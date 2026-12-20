<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { CloudDownload, Search, Zap } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { isValidProviderBaseUrl, useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

defineProps<{ open?: boolean; inline?: boolean }>()
const emit = defineEmits<{ close: []; saved: [] }>()

const { t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()

interface Preset {
  id: string
  name: string
  baseUrl: string
  format: 'openai' | 'anthropic'
  local?: boolean
  custom?: boolean
}

const CLOUD_PRESETS: Preset[] = [
  { id: 'deepseek', name: 'DeepSeek', baseUrl: 'https://api.deepseek.com/v1', format: 'openai' },
  { id: 'openai', name: 'OpenAI', baseUrl: 'https://api.openai.com/v1', format: 'openai' },
  { id: 'anthropic', name: 'Anthropic', baseUrl: 'https://api.anthropic.com', format: 'anthropic' },
  { id: 'gemini', name: 'Google Gemini', baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai', format: 'openai' },
  { id: 'siliconflow', name: 'SiliconFlow', baseUrl: 'https://api.siliconflow.cn/v1', format: 'openai' },
  { id: 'zhipu', name: 'Zhipu AI', baseUrl: 'https://open.bigmodel.cn/api/paas/v4', format: 'openai' },
  { id: 'custom-cloud', name: 'Custom Cloud', baseUrl: '', format: 'openai', custom: true },
]

const LOCAL_PRESETS: Preset[] = [
  { id: 'ollama', name: 'Ollama', baseUrl: 'http://127.0.0.1:11434/v1', format: 'openai', local: true },
  { id: 'lmstudio', name: 'LM Studio', baseUrl: 'http://127.0.0.1:1234/v1', format: 'openai', local: true },
  { id: 'llamacpp', name: 'llama.cpp', baseUrl: 'http://127.0.0.1:8080/v1', format: 'openai', local: true },
  { id: 'custom-local', name: 'Custom Local', baseUrl: 'http://127.0.0.1:8000/v1', format: 'openai', local: true, custom: true },
]

const NON_CHAT_RE = /(embed|embedding|whisper|tts|speech|dall-e|imagen|flux|rerank|moderation|transcribe|audio-preview)/i

const tab = ref<'cloud' | 'local'>('cloud')
const selectedId = ref('deepseek')
const name = ref('DeepSeek')
const baseUrl = ref('https://api.deepseek.com/v1')
const format = ref<'openai' | 'anthropic'>('openai')
const apiKey = ref('')
const model = ref('')
const modelFilter = ref('')
const fetchedModels = ref<string[]>([])
const fetching = ref(false)
const testing = ref(false)
const saving = ref(false)
const testResult = ref<{ ok: boolean; text: string } | null>(null)

const activePresets = computed(() => (tab.value === 'cloud' ? CLOUD_PRESETS : LOCAL_PRESETS))
const currentPreset = computed(() => [...CLOUD_PRESETS, ...LOCAL_PRESETS].find(p => p.id === selectedId.value))
const isLocal = computed(() => currentPreset.value?.local === true)
const isCustom = computed(() => currentPreset.value?.custom === true)

const filteredModels = computed(() => {
  const q = modelFilter.value.trim().toLowerCase()
  if (q) return fetchedModels.value.filter(m => m.toLowerCase().includes(q))
  const chatOnly = fetchedModels.value.filter(m => !NON_CHAT_RE.test(m))
  return chatOnly.length ? chatOnly : fetchedModels.value
})

function switchTab(next: 'cloud' | 'local') {
  tab.value = next
  const first = (next === 'cloud' ? CLOUD_PRESETS : LOCAL_PRESETS)[0]
  if (first) pickPreset(first)
}

function pickPreset(p: Preset) {
  selectedId.value = p.id
  name.value = p.custom ? (p.local ? t('customLocal') : t('customCloud')) : p.name
  baseUrl.value = p.baseUrl
  format.value = p.format
  fetchedModels.value = []
  modelFilter.value = ''
  model.value = ''
  testResult.value = null
}

// Auto-detect provider when user pastes a recognized cloud API key (never overwrite custom URLs)
watch(apiKey, (val) => {
  const trimmed = val.trim()
  if (tab.value !== 'cloud' || !trimmed || isCustom.value) return
  if (currentPreset.value && baseUrl.value.trim() && baseUrl.value.trim() !== currentPreset.value.baseUrl) return
  if (trimmed.startsWith('sk-ant-') && selectedId.value !== 'anthropic') {
    const p = CLOUD_PRESETS.find(item => item.id === 'anthropic')
    if (p) pickPreset(p)
  } else if (trimmed.startsWith('AIza') && selectedId.value !== 'gemini') {
    const p = CLOUD_PRESETS.find(item => item.id === 'gemini')
    if (p) pickPreset(p)
  }
})

async function fetchModels() {
  const url = baseUrl.value.trim()
  if (!isValidProviderBaseUrl(url)) {
    toast.warning(t('invalidBaseUrl'))
    return
  }
  fetching.value = true
  try {
    const res = await configApi.fetchProviderModels({
      base_url: url,
      api_format: format.value,
      api_key: apiKey.value.trim() || undefined,
    })
    fetchedModels.value = res.models || []
    if (filteredModels.value.length && !model.value) model.value = filteredModels.value[0]!
    if (!fetchedModels.value.length) toast.info(t('modelPickerEmpty'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    fetching.value = false
  }
}

async function testConnection() {
  const url = baseUrl.value.trim()
  if (!isValidProviderBaseUrl(url)) {
    testResult.value = { ok: false, text: t('invalidBaseUrl') }
    return
  }
  const chosenModel = model.value.trim()
  if (!chosenModel) {
    testResult.value = { ok: false, text: t('modelRequiredBeforeTest') }
    return
  }
  testing.value = true
  testResult.value = null
  try {
    const res = await store.testProvider({
      base_url: url,
      api_format: format.value,
      api_key: apiKey.value.trim() || undefined,
      model: chosenModel,
    })
    testResult.value = { ok: res.ok, text: res.message || res.error || (res.ok ? t('testSucceeded') : t('testFailed')) }
  } catch (err) {
    testResult.value = { ok: false, text: errorMessage(err) }
  } finally {
    testing.value = false
  }
}

async function saveAndActivate() {
  const url = baseUrl.value.trim()
  if (!isValidProviderBaseUrl(url)) {
    toast.error(t('invalidBaseUrl'))
    return
  }
  const chosen = model.value.trim()
  if (!chosen) return
  saving.value = true
  try {
    const existing = store.config.ai_providers || []
    const baseSlug = selectedId.value.replace(/[^a-z0-9_-]/gi, '') || 'provider'
    let pid = baseSlug
    let suffix = 2
    while (existing.some(p => p.id === pid)) {
      pid = `${baseSlug}_${suffix++}`
    }
    const chatPool = fetchedModels.value.filter(m => !NON_CHAT_RE.test(m))
    const catalogPool = chatPool.length ? chatPool : fetchedModels.value
    const discovered = [chosen, ...catalogPool.filter(m => m !== chosen)].slice(0, 12)
    const capabilities: Record<string, string> = {}
    for (const m of discovered) capabilities[m] = 'chat'

    const nextProviders = [
      ...existing,
      {
        id: pid,
        name: name.value.trim() || pid,
        base_url: url,
        api_format: format.value,
        models: discovered,
        model_capabilities: capabilities,
      },
    ]
    const patch: Record<string, unknown> = {
      ai_providers: nextProviders,
      llm_provider_ref: pid,
      model: chosen,
    }
    if (apiKey.value.trim()) patch[`ai_provider_key_${pid}`] = apiKey.value.trim()
    await store.savePatch(patch)
    toast.success(t('settingsSaved'))
    emit('saved')
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <!-- Inline Reusable Body -->
  <template v-if="inline">
    <div class="space-y-4">
      <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 gap-1">
        <button
          type="button"
          class="h-8 px-3.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors"
          :class="tab === 'cloud' ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] shadow-xs' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          @click="switchTab('cloud')"
        >
          {{ t('cloudProviders') }}
        </button>
        <button
          type="button"
          class="h-8 px-3.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors"
          :class="tab === 'local' ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] shadow-xs' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          @click="switchTab('local')"
        >
          {{ t('localProviders') }}
        </button>
      </div>

      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="p in activePresets"
          :key="p.id"
          type="button"
          class="h-8 px-3 rounded-lg border text-xs font-medium transition-colors cursor-pointer"
          :class="selectedId === p.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="pickPreset(p)"
        >
          {{ p.custom ? (p.local ? t('customLocal') : t('customCloud')) : p.name }}
        </button>
      </div>

      <div class="space-y-1">
        <label class="text-xs font-medium text-[var(--text-secondary)]">
          {{ t('apiKeyLabel') }} <span v-if="isLocal" class="text-[var(--text-muted)] font-normal">({{ t('optional') }})</span>
        </label>
        <DfInput v-model="apiKey" type="password" placeholder="sk-..." />
      </div>

      <details :open="isCustom" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 px-3.5 py-2.5">
        <summary class="text-xs font-medium text-[var(--text-secondary)] cursor-pointer select-none flex items-center justify-between gap-2">
          <span>{{ name }} · {{ format }}</span>
          <span class="font-mono text-[11px] text-[var(--text-muted)] truncate">{{ baseUrl || t('baseUrlLabel') }}</span>
        </summary>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-3">
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('providerName') }}</label>
            <DfInput v-model="name" />
          </div>
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('apiFormat') }}</label>
            <select v-model="format" class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none">
              <option value="openai">{{ t('apiFormatOpenAI') }}</option>
              <option value="anthropic">Anthropic</option>
            </select>
          </div>
          <div class="sm:col-span-2 space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('baseUrlLabel') }}</label>
            <DfInput v-model="baseUrl" placeholder="https://api.example.com/v1" />
          </div>
        </div>
      </details>

      <div class="space-y-2 pt-1">
        <div class="flex items-center justify-between gap-2">
          <label class="text-xs font-medium text-[var(--text-secondary)]">
            {{ t('modelRoleMain') }}
            <span v-if="filteredModels.length" class="ml-1.5 px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10.5px] text-[var(--accent-strong)]">{{ filteredModels.length }}</span>
          </label>
          <DfButton size="xs" :loading="fetching" @click="fetchModels">
            <CloudDownload class="h-3.5 w-3.5" />
            <span>{{ t('providerRefreshCatalog') }}</span>
          </DfButton>
        </div>
        <DfInput v-model="model" :placeholder="t('providerModelPlaceholder')" />
        <div v-if="fetchedModels.length" class="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5">
          <div class="relative">
            <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              v-model="modelFilter"
              type="search"
              :placeholder="t('filterModelsPlaceholder')"
              class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none"
            />
          </div>
          <div class="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto">
            <button
              v-for="m in filteredModels"
              :key="m"
              type="button"
              class="px-2 py-1 rounded-md text-[11.5px] font-mono border cursor-pointer"
              :class="model === m
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
              @click="model = m"
            >
              {{ m }}
            </button>
          </div>
        </div>
      </div>

      <p
        v-if="testResult"
        class="rounded-lg px-3 py-2 text-xs border"
        :class="testResult.ok
          ? 'bg-[var(--success-soft)] border-[color-mix(in_srgb,var(--success)_35%,transparent)] text-[var(--success)]'
          : 'bg-[var(--danger-soft)] border-[color-mix(in_srgb,var(--danger)_35%,transparent)] text-[var(--danger)]'"
      >
        {{ testResult.text }}
      </p>

      <div class="flex flex-wrap items-center justify-end gap-2 pt-2">
        <DfButton size="sm" :loading="testing" @click="testConnection">
          <Zap class="h-3.5 w-3.5" />
          <span>{{ t('testConnection') }}</span>
        </DfButton>
        <DfButton size="sm" variant="primary" :loading="saving" :disabled="!baseUrl.trim() || !model.trim()" @click="saveAndActivate">
          {{ t('saveAndSetMain') }}
        </DfButton>
      </div>
    </div>
  </template>

  <!-- Modal Wrapper Mode -->
  <DfModal v-else :open="Boolean(open)" :title="t('quickAiSetup')" :subtitle="t('quickAiSetupSubtitle')" width="max-w-xl" @close="emit('close')">
    <div class="space-y-4">
      <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 gap-1">
        <button
          type="button"
          class="h-8 px-3.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors"
          :class="tab === 'cloud' ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] shadow-xs' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          @click="switchTab('cloud')"
        >
          {{ t('cloudProviders') }}
        </button>
        <button
          type="button"
          class="h-8 px-3.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors"
          :class="tab === 'local' ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] shadow-xs' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          @click="switchTab('local')"
        >
          {{ t('localProviders') }}
        </button>
      </div>

      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="p in activePresets"
          :key="p.id"
          type="button"
          class="h-8 px-3 rounded-lg border text-xs font-medium transition-colors cursor-pointer"
          :class="selectedId === p.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="pickPreset(p)"
        >
          {{ p.custom ? (p.local ? t('customLocal') : t('customCloud')) : p.name }}
        </button>
      </div>

      <div class="space-y-1">
        <label class="text-xs font-medium text-[var(--text-secondary)]">
          {{ t('apiKeyLabel') }} <span v-if="isLocal" class="text-[var(--text-muted)] font-normal">({{ t('optional') }})</span>
        </label>
        <DfInput v-model="apiKey" type="password" placeholder="sk-..." />
      </div>

      <details :open="isCustom" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 px-3.5 py-2.5">
        <summary class="text-xs font-medium text-[var(--text-secondary)] cursor-pointer select-none flex items-center justify-between gap-2">
          <span>{{ name }} · {{ format }}</span>
          <span class="font-mono text-[11px] text-[var(--text-muted)] truncate">{{ baseUrl || t('baseUrlLabel') }}</span>
        </summary>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-3">
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('providerName') }}</label>
            <DfInput v-model="name" />
          </div>
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('apiFormat') }}</label>
            <select v-model="format" class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none">
              <option value="openai">{{ t('apiFormatOpenAI') }}</option>
              <option value="anthropic">Anthropic</option>
            </select>
          </div>
          <div class="sm:col-span-2 space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('baseUrlLabel') }}</label>
            <DfInput v-model="baseUrl" placeholder="https://api.example.com/v1" />
          </div>
        </div>
      </details>

      <div class="space-y-2 pt-1 border-t border-[var(--border-subtle)]">
        <div class="flex items-center justify-between gap-2">
          <label class="text-xs font-medium text-[var(--text-secondary)]">
            {{ t('modelRoleMain') }}
            <span v-if="filteredModels.length" class="ml-1.5 px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10.5px] text-[var(--accent-strong)]">{{ filteredModels.length }}</span>
          </label>
          <DfButton size="xs" :loading="fetching" @click="fetchModels">
            <CloudDownload class="h-3.5 w-3.5" />
            <span>{{ t('providerRefreshCatalog') }}</span>
          </DfButton>
        </div>
        <DfInput v-model="model" :placeholder="t('providerModelPlaceholder')" />
        <div v-if="fetchedModels.length" class="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5">
          <div class="relative">
            <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              v-model="modelFilter"
              type="search"
              :placeholder="t('filterModelsPlaceholder')"
              class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none"
            />
          </div>
          <div class="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto">
            <button
              v-for="m in filteredModels"
              :key="m"
              type="button"
              class="px-2 py-1 rounded-md text-[11.5px] font-mono border cursor-pointer"
              :class="model === m
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
              @click="model = m"
            >
              {{ m }}
            </button>
          </div>
        </div>
      </div>

      <p
        v-if="testResult"
        class="rounded-lg px-3 py-2 text-xs border"
        :class="testResult.ok
          ? 'bg-[var(--success-soft)] border-[color-mix(in_srgb,var(--success)_35%,transparent)] text-[var(--success)]'
          : 'bg-[var(--danger-soft)] border-[color-mix(in_srgb,var(--danger)_35%,transparent)] text-[var(--danger)]'"
      >
        {{ testResult.text }}
      </p>
    </div>

    <template #footer>
      <DfButton size="sm" :loading="testing" @click="testConnection">
        <Zap class="h-3.5 w-3.5" />
        <span>{{ t('testConnection') }}</span>
      </DfButton>
      <DfButton size="sm" variant="primary" :loading="saving" :disabled="!baseUrl.trim() || !model.trim()" @click="saveAndActivate">
        {{ t('saveAndSetMain') }}
      </DfButton>
    </template>
  </DfModal>
</template>

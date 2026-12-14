<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { saveCanonicalDfConfig, testTownAiProvider } from '../api'
import { townSound } from '../sound'
import { useTownStore } from '../store'
import type { TownAiProviderSummary } from '../types'
import { useToastStore } from '@/stores/useToastStore'
import TownIcon from './TownIcon.vue'

const store = useTownStore()
const toast = useToastStore()
const confirm = (opts: { title?: string; content: string; danger?: boolean }) =>
  toast.confirm({ title: opts.title || store.copy.v4.aiDeleteProviderBtn, content: opts.content, danger: opts.danger ?? true })
const router = useRouter()

type AiModalTab = 'routing' | 'providers'
const activeTab = ref<AiModalTab>('routing')

// Tab 1: Capability-level Model Routing (independent LLM & ImageGen bindings)
const llmProviderRef = ref('')
const llmModel = ref('')
const imagegenEnabled = ref(false)
const imagegenProviderRef = ref('')
const imagegenModel = ref('')
const savingRouting = ref(false)

// Tab 2: Canonical ai_providers Catalog Editor
const editingProviderId = ref('') // empty means creating a new provider
const draftName = ref('')
const draftBaseUrl = ref('')
const draftApiFormat = ref<'openai' | 'anthropic'>('openai')
const draftApiKey = ref('')
const draftModelsText = ref('')
const savingProvider = ref(false)

// Connectivity probe state
const testingId = ref('')
const testStatus = ref<'none' | 'ok' | 'fail'>('none')
const testTarget = ref<'llm' | 'provider'>('llm')

const providers = computed<TownAiProviderSummary[]>(() => store.aiStatus?.providers ?? [])

const selectedLlmProvider = computed(() =>
  providers.value.find((p) => p.id === llmProviderRef.value) ?? null,
)
const selectedImageProvider = computed(() =>
  providers.value.find((p) => p.id === imagegenProviderRef.value) ?? null,
)
const activeProviderObj = computed(() =>
  providers.value.find((p) => p.id === editingProviderId.value) ?? null,
)

function providerHue(id: string): string {
  let hash = 0
  for (const ch of id) hash = ((hash << 5) - hash) + ch.charCodeAt(0)
  return `hsl(${Math.abs(hash) % 360} 58% 48%)`
}

function loadProviderIntoEditor(p: TownAiProviderSummary | null) {
  testStatus.value = 'none'
  if (!p) {
    editingProviderId.value = ''
    draftName.value = ''
    draftBaseUrl.value = ''
    draftApiFormat.value = 'openai'
    draftApiKey.value = ''
    draftModelsText.value = ''
    return
  }
  editingProviderId.value = p.id
  draftName.value = p.name
  draftBaseUrl.value = p.baseUrl
  draftApiFormat.value = p.apiFormat
  draftApiKey.value = ''
  draftModelsText.value = (p.models ?? []).join(', ')
}

function syncFromStoreStatus() {
  const st = store.aiStatus
  llmProviderRef.value = st?.llm.providerRef || ''
  llmModel.value = st?.llm.model || ''
  imagegenEnabled.value = Boolean(st?.imagegen.enabled)
  imagegenProviderRef.value = st?.imagegen.providerRef || ''
  imagegenModel.value = st?.imagegen.model || ''

  const list = st?.providers ?? []
  if (list.length > 0) {
    const pick =
      list.find((p) => p.id === editingProviderId.value) ??
      list.find((p) => p.id === st?.llm.providerRef) ??
      list[0]
    loadProviderIntoEditor(pick)
  } else {
    loadProviderIntoEditor(null)
  }
}

watch(
  () => store.aiSetupOpen,
  async (open) => {
    if (!open) return
    testStatus.value = 'none'
    await store.refreshAiStatus()
    syncFromStoreStatus()
    if (providers.value.length === 0) {
      activeTab.value = 'providers'
    } else {
      activeTab.value = 'routing'
    }
  },
)

function onLlmProviderChanged() {
  const models = selectedLlmProvider.value?.models ?? []
  if (models.length > 0 && !models.includes(llmModel.value.trim())) {
    llmModel.value = models[0]
  }
}

function onImageProviderChanged() {
  const models = selectedImageProvider.value?.models ?? []
  if (models.length > 0 && !models.includes(imagegenModel.value.trim())) {
    const imgGuess = models.find((m) => /image|seedream|flux|dall|kolors|cogview/i.test(m))
    imagegenModel.value = imgGuess || models[0]
  }
}

async function handleSaveRouting() {
  if (savingRouting.value) return
  savingRouting.value = true
  testStatus.value = 'none'
  try {
    const payload: Record<string, unknown> = {
      llm_provider_ref: llmProviderRef.value.trim(),
      model: llmModel.value.trim(),
      imagegen_enabled: Boolean(imagegenEnabled.value),
      imagegen_provider_ref: imagegenProviderRef.value.trim(),
      imagegen_model: imagegenModel.value.trim(),
    }
    await saveCanonicalDfConfig(payload)
    await store.refreshAiStatus()
    syncFromStoreStatus()
    townSound.sealContract()
    store.notify(store.copy.v4.aiSavedToast)
  } catch {
    testTarget.value = 'llm'
    testStatus.value = 'fail'
  } finally {
    savingRouting.value = false
  }
}

function startNewProvider() {
  townSound.click()
  loadProviderIntoEditor(null)
}

function serializeProviders(override?: {
  id: string
  name: string
  base_url: string
  api_format: 'openai' | 'anthropic'
  models: string[]
}, removeId?: string) {
  const list = providers.value
    .filter((p) => p.id !== removeId)
    .map((p) => ({
      id: p.id,
      name: p.name,
      base_url: p.baseUrl,
      api_format: p.apiFormat,
      models: p.models ?? [],
    }))
  if (override) {
    const idx = list.findIndex((p) => p.id === override.id)
    if (idx >= 0) list[idx] = override
    else list.push(override)
  }
  return list
}

async function handleSaveProvider() {
  if (savingProvider.value || !draftBaseUrl.value.trim()) return
  savingProvider.value = true
  testStatus.value = 'none'
  try {
    const providerId = editingProviderId.value || `town_${Date.now().toString(36)}`
    const parsedModels = draftModelsText.value
      .split(/[\n,]+/)
      .map((m) => m.trim())
      .filter(Boolean)
      .filter((m, i, arr) => arr.indexOf(m) === i)
    const entry = {
      id: providerId,
      name: draftName.value.trim() || providerId,
      base_url: draftBaseUrl.value.trim(),
      api_format: draftApiFormat.value,
      models: parsedModels,
    }
    const payload: Record<string, unknown> = {
      ai_providers: serializeProviders(entry),
    }
    if (draftApiKey.value.trim()) {
      payload[`ai_provider_key_${providerId}`] = draftApiKey.value.trim()
    }
    await saveCanonicalDfConfig(payload)
    editingProviderId.value = providerId
    draftApiKey.value = ''
    await store.refreshAiStatus()
    const saved = providers.value.find((p) => p.id === providerId) ?? null
    loadProviderIntoEditor(saved)
    townSound.sealContract()
    store.notify(store.copy.v4.aiSavedToast)
  } catch {
    testTarget.value = 'provider'
    testStatus.value = 'fail'
  } finally {
    savingProvider.value = false
  }
}

async function handleDeleteProvider() {
  const targetId = editingProviderId.value
  if (!targetId || savingProvider.value) return
  if (!(await confirm({ content: store.copy.v4.aiDeleteProviderConfirm }))) return
  savingProvider.value = true
  testStatus.value = 'none'
  try {
    const payload: Record<string, unknown> = {
      ai_providers: serializeProviders(undefined, targetId),
      [`ai_provider_key_${targetId}`]: '',
    }
    if (llmProviderRef.value === targetId) {
      payload.llm_provider_ref = ''
    }
    if (imagegenProviderRef.value === targetId) {
      payload.imagegen_provider_ref = ''
      payload.imagegen_enabled = false
    }
    await saveCanonicalDfConfig(payload)
    editingProviderId.value = ''
    await store.refreshAiStatus()
    syncFromStoreStatus()
    townSound.click()
    store.notify(store.copy.v4.aiSavedToast)
  } finally {
    savingProvider.value = false
  }
}

async function handleTestProvider(refId: string, target: 'llm' | 'provider') {
  if (!refId || testingId.value) return
  testingId.value = refId
  testTarget.value = target
  testStatus.value = 'none'
  try {
    const res = await testTownAiProvider(refId)
    testStatus.value = res.ok ? 'ok' : 'fail'
  } catch {
    testStatus.value = 'fail'
  } finally {
    testingId.value = ''
  }
}

function openFullDfSettings() {
  store.aiSetupOpen = false
  router.push({ name: 'settings', query: { section: 'models' } })
}
</script>

<template>
  <div v-if="store.aiSetupOpen" class="town-overlay-backdrop" @click.self="store.aiSetupOpen = false">
    <div class="tw-card ai-modal">
      <header class="ai-head">
        <div>
          <h3><TownIcon name="sparkles" :size="18" /> {{ store.copy.v4.aiSetupTitle }}</h3>
          <p>{{ store.copy.v4.aiSetupSubtitle }}</p>
        </div>
        <div class="ai-head-right">
          <button data-df-ui="town" class="town-btn town-btn-sm" @click="openFullDfSettings">
            <TownIcon name="sliders" :size="12" />
            <span>{{ store.copy.v4.aiOpenFullSettingsBtn }}</span>
          </button>
          <button data-df-ui="town" class="town-btn town-btn-sm" @click="store.aiSetupOpen = false">
            <TownIcon name="close" :size="14" />
          </button>
        </div>
      </header>

      <!-- Dual-Tab Switcher mirroring DiceFrame Settings (Model Routing + Providers) -->
      <nav class="ai-tabs">
        <button
          data-df-ui="town"
          class="ai-tab-btn"
          :class="{ active: activeTab === 'routing' }"
          @click="activeTab = 'routing'"
        >
          <span>{{ store.copy.v4.aiTabRouting }}</span>
          <span class="ai-tab-dot" :class="{ ok: store.aiStatus?.llm.ready }" />
        </button>
        <button
          data-df-ui="town"
          class="ai-tab-btn"
          :class="{ active: activeTab === 'providers' }"
          @click="activeTab = 'providers'"
        >
          <span>{{ store.copy.v4.aiTabProviders }} ({{ providers.length }})</span>
        </button>
      </nav>

      <!-- TAB 1: MODEL ROUTING (Independent LLM + Independent ImageGen) -->
      <div v-if="activeTab === 'routing'" class="ai-pane">
        <div v-if="providers.length === 0" class="ai-empty-banner">
          <p>{{ store.copy.v4.aiNoProvidersHint }}</p>
          <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="activeTab = 'providers'">
            <TownIcon name="plus" :size="12" />
            <span>{{ store.copy.v4.aiAddProviderBtn }}</span>
          </button>
        </div>

        <div class="ai-routing-grid">
          <!-- Capability Card A: Dialogue / Scenario LLM -->
          <section class="ai-cap-card">
            <div class="ai-cap-head">
              <strong>{{ store.copy.v4.aiLlmLabel }}</strong>
              <span class="ai-pill" :class="store.aiStatus?.llm.ready ? 'ok' : 'warn'">
                {{ store.aiStatus?.llm.ready ? store.copy.v4.aiReadyBadge : store.copy.v4.aiNotConfiguredBadge }}
              </span>
            </div>

            <label class="ai-field">
              <span>{{ store.copy.v4.aiSelectProviderLabel }}</span>
              <select v-model="llmProviderRef" @change="onLlmProviderChanged">
                <option value="">{{ store.copy.v4.aiSelectProviderPlaceholder }}</option>
                <option v-for="p in providers" :key="p.id" :value="p.id">
                  {{ p.name }} ({{ p.hasKey ? store.copy.v4.aiKeyPresentBadge : store.copy.v4.aiKeyMissingBadge }})
                </option>
              </select>
            </label>

            <label class="ai-field">
              <span>{{ store.copy.v4.aiLlmModelLabel }}</span>
              <input
                v-model="llmModel"
                type="text"
                list="tw-llm-model-list"
                placeholder="deepseek-chat / gpt-4o-mini"
              />
              <datalist id="tw-llm-model-list">
                <option v-for="m in (selectedLlmProvider?.models ?? [])" :key="m" :value="m" />
              </datalist>
            </label>

            <div class="ai-cap-foot">
              <button
                data-df-ui="town"
                class="town-btn town-btn-sm"
                :disabled="!llmProviderRef || Boolean(testingId)"
                @click="handleTestProvider(llmProviderRef, 'llm')"
              >
                <span>{{ testingId === llmProviderRef && testTarget === 'llm' ? '...' : store.copy.v4.aiTestBtn }}</span>
              </button>
              <span v-if="testTarget === 'llm' && testStatus === 'ok'" class="ai-test-msg ok">{{ store.copy.v4.aiTestOk }}</span>
              <span v-if="testTarget === 'llm' && testStatus === 'fail'" class="ai-test-msg fail">{{ store.copy.v4.aiTestFail }}</span>
            </div>
          </section>

          <!-- Capability Card B: Independent AI ImageGen -->
          <section class="ai-cap-card">
            <div class="ai-cap-head">
              <strong>{{ store.copy.v4.aiImageGenLabel }}</strong>
              <span
                class="ai-pill"
                :class="store.aiStatus?.imagegen.ready ? 'ok' : (imagegenEnabled ? 'warn' : 'muted')"
              >
                {{
                  store.aiStatus?.imagegen.ready
                    ? store.copy.v4.aiReadyBadge
                    : (imagegenEnabled ? store.copy.v4.aiNotConfiguredBadge : store.copy.v4.aiDisabledBadge)
                }}
              </span>
            </div>

            <label class="ai-toggle-row">
              <input v-model="imagegenEnabled" type="checkbox" />
              <span>{{ store.copy.v4.aiEnableImageGenLabel }}</span>
            </label>

            <label class="ai-field">
              <span>{{ store.copy.v4.aiSelectProviderLabel }}</span>
              <select v-model="imagegenProviderRef" :disabled="!imagegenEnabled" @change="onImageProviderChanged">
                <option value="">{{ store.copy.v4.aiSelectProviderPlaceholder }}</option>
                <option v-for="p in providers" :key="p.id" :value="p.id">
                  {{ p.name }} ({{ p.hasKey ? store.copy.v4.aiKeyPresentBadge : store.copy.v4.aiKeyMissingBadge }})
                </option>
              </select>
            </label>

            <label class="ai-field">
              <span>{{ store.copy.v4.aiImageModelLabel }}</span>
              <input
                v-model="imagegenModel"
                type="text"
                list="tw-img-model-list"
                :disabled="!imagegenEnabled"
                placeholder="doubao-seedream-5-5-261028 / gpt-image-1"
              />
              <datalist id="tw-img-model-list">
                <option v-for="m in (selectedImageProvider?.models ?? [])" :key="m" :value="m" />
              </datalist>
            </label>
          </section>
        </div>

        <div class="ai-actions">
          <button data-df-ui="town" class="town-btn town-btn-brass" :disabled="savingRouting" @click="handleSaveRouting">
            <span>{{ store.copy.v4.aiSaveRoutingBtn }}</span>
          </button>
          <button data-df-ui="town" class="town-btn" @click="activeTab = 'providers'">
            <TownIcon name="plus" :size="13" />
            <span>{{ store.copy.v4.aiTabProviders }}</span>
          </button>
        </div>

        <div class="ai-fallback-note">
          <strong>{{ store.copy.v4.aiImageFallbackTitle }}</strong>
          <p>{{ store.copy.v4.aiImageFallbackDesc }}</p>
        </div>
      </div>

      <!-- TAB 2: SHARED AI_PROVIDERS DIRECTORY -->
      <div v-else class="ai-provider-split">
        <aside class="ai-provider-list">
          <div class="ai-provider-items">
            <button
              v-for="p in providers"
              :key="p.id"
              data-df-ui="town"
              class="ai-prov-item"
              :class="{ active: editingProviderId === p.id }"
              @click="loadProviderIntoEditor(p)"
            >
              <span class="ai-prov-mark" :style="{ background: providerHue(p.id) }">
                {{ (p.name || p.id).slice(0, 1).toUpperCase() }}
              </span>
              <div class="ai-prov-meta">
                <strong>{{ p.name }}</strong>
                <small>{{ store.copy.v4.aiProviderModelsCount((p.models ?? []).length) }}</small>
              </div>
              <i class="ai-prov-dot" :class="{ ready: p.hasKey }" />
            </button>
          </div>
          <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass ai-add-prov-btn" @click="startNewProvider">
            <TownIcon name="plus" :size="12" />
            <span>{{ store.copy.v4.aiAddProviderBtn }}</span>
          </button>
        </aside>

        <div class="ai-form-box">
          <h4>{{ store.copy.v4.aiQuickAddTitle }}</h4>

          <div class="ai-grid-2">
            <label class="ai-field">
              <span>{{ store.copy.v4.aiProviderNameLabel }}</span>
              <input v-model="draftName" type="text" placeholder="DeepSeek / Seedream / OpenAI" />
            </label>
            <label class="ai-field">
              <span>{{ store.copy.v4.aiApiFormatLabel }}</span>
              <select v-model="draftApiFormat">
                <option value="openai">OpenAI Compatible</option>
                <option value="anthropic">Anthropic</option>
              </select>
            </label>
          </div>

          <label class="ai-field">
            <span>{{ store.copy.v4.aiBaseUrlLabel }}</span>
            <input v-model="draftBaseUrl" type="text" placeholder="https://api.openai.com/v1" />
          </label>

          <label class="ai-field">
            <span>{{ store.copy.v4.aiApiKeyLabel }}</span>
            <input
              v-model="draftApiKey"
              type="password"
              :placeholder="activeProviderObj?.hasKey ? store.copy.v4.aiKeySavedPlaceholder : 'sk-...'"
            />
          </label>

          <label class="ai-field">
            <span>{{ store.copy.v4.aiModelsListLabel }}</span>
            <input
              v-model="draftModelsText"
              type="text"
              placeholder="deepseek-chat, doubao-seedream-5-5-261028"
            />
          </label>

          <div class="ai-actions">
            <button data-df-ui="town" class="town-btn town-btn-brass" :disabled="savingProvider || !draftBaseUrl.trim()" @click="handleSaveProvider">
              <span>{{ store.copy.v4.aiSaveProviderBtn }}</span>
            </button>
            <button
              v-if="editingProviderId"
              data-df-ui="town"
              class="town-btn"
              :disabled="Boolean(testingId)"
              @click="handleTestProvider(editingProviderId, 'provider')"
            >
              <span>{{ testingId === editingProviderId && testTarget === 'provider' ? '...' : store.copy.v4.aiTestBtn }}</span>
            </button>
            <button
              v-if="editingProviderId"
              data-df-ui="town"
              class="town-btn town-btn-danger"
              :disabled="savingProvider"
              @click="handleDeleteProvider"
            >
              <TownIcon name="trash" :size="13" />
              <span>{{ store.copy.v4.aiDeleteProviderBtn }}</span>
            </button>
            <span v-if="testTarget === 'provider' && testStatus === 'ok'" class="ai-test-msg ok">{{ store.copy.v4.aiTestOk }}</span>
            <span v-if="testTarget === 'provider' && testStatus === 'fail'" class="ai-test-msg fail">{{ store.copy.v4.aiTestFail }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ai-modal {
  width: min(820px, 95vw);
  max-height: 90vh;
  overflow-y: auto;
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.ai-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.ai-head h3 {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 8px;
}
.ai-head p {
  margin: 4px 0 0;
  font-size: 12.5px;
  color: var(--tw-parchment-muted);
}
.ai-head-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.ai-tabs {
  display: flex;
  gap: 6px;
  border-bottom: 1px solid var(--tw-brass-dim);
  padding-bottom: 8px;
}
.ai-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 32px;
  padding: 0 14px;
  border-radius: 9px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment-muted);
  font-size: 12.5px;
  font-weight: 700;
  cursor: pointer;
}
.ai-tab-btn.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
  color: var(--tw-parchment);
}
.ai-tab-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #f59e0b;
}
.ai-tab-dot.ok {
  background: #34d399;
}
.ai-pane {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.ai-empty-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 13px;
  border-radius: 10px;
  background: var(--tw-brass-faint);
  border: 1px dashed var(--tw-brass-dim);
  font-size: 12.5px;
}
.ai-empty-banner p {
  margin: 0;
}
.ai-routing-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.ai-cap-card {
  padding: 14px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ai-cap-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}
.ai-cap-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: auto;
}
.ai-toggle-row {
  display: flex !important;
  align-items: center;
  gap: 8px;
  margin: 0 !important;
  font-size: 12px;
  font-weight: 700;
  color: var(--tw-parchment);
  cursor: pointer;
}
.ai-toggle-row input {
  width: 15px;
  height: 15px;
  margin: 0;
  flex-shrink: 0;
}
.ai-pill {
  font-size: 10.5px;
  font-weight: 800;
  padding: 2px 8px;
  border-radius: 99px;
  white-space: nowrap;
}
.ai-pill.ok {
  background: rgba(52, 211, 153, 0.2);
  color: var(--tw-jade);
}
.ai-pill.warn {
  background: rgba(245, 158, 11, 0.2);
  color: #f59e0b;
}
.ai-pill.muted {
  background: rgba(148, 163, 184, 0.18);
  color: var(--tw-parchment-muted);
}
.ai-provider-split {
  display: grid;
  grid-template-columns: 220px 1fr;
  gap: 12px;
  align-items: start;
}
.ai-provider-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
}
.ai-provider-items {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 280px;
  overflow-y: auto;
}
.ai-prov-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 8px;
  border-radius: 9px;
  border: 1px solid transparent;
  background: var(--tw-surface-2);
  color: var(--tw-parchment);
  text-align: left;
  cursor: pointer;
}
.ai-prov-item.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.ai-prov-mark {
  width: 28px;
  height: 28px;
  border-radius: 7px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 800;
  color: #ffffff;
  flex-shrink: 0;
}
.ai-prov-meta {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.ai-prov-meta strong {
  font-size: 12px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ai-prov-meta small {
  font-size: 10.5px;
  color: var(--tw-parchment-muted);
}
.ai-prov-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #64748b;
  flex-shrink: 0;
}
.ai-prov-dot.ready {
  background: #34d399;
}
.ai-add-prov-btn {
  width: 100%;
}
.ai-form-box {
  padding: 14px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ai-form-box h4 {
  margin: 0;
  font-size: 13.5px;
}
.ai-grid-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.ai-field {
  display: flex !important;
  flex-direction: column;
  gap: 5px;
  margin: 0 !important;
  font-size: 12px;
  font-weight: 600;
  color: var(--tw-parchment);
}
.ai-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.ai-test-msg {
  font-size: 12px;
  font-weight: 700;
}
.ai-test-msg.ok {
  color: var(--tw-jade);
}
.ai-test-msg.fail {
  color: var(--tw-crimson);
}
.ai-fallback-note {
  padding: 11px 13px;
  border-radius: 11px;
  background: var(--tw-brass-faint);
  border-left: 3px solid var(--tw-brass);
  font-size: 12px;
}
.ai-fallback-note p {
  margin: 4px 0 0;
  color: var(--tw-parchment-muted);
}
@media (max-width: 720px) {
  .ai-routing-grid,
  .ai-provider-split,
  .ai-grid-2 {
    grid-template-columns: 1fr;
  }
}
</style>

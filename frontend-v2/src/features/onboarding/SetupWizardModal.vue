<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { errorMessage } from '@/api/client'
import { useLocale } from '@/composables/useLocale'
import { providerSecretKey, useSettingsStore, type AiProviderInput } from '@/stores/useSettingsStore'
import Modal from '@/components/ui/Modal.vue'
import DiamondStepper from '@/components/ui/DiamondStepper.vue'
import { medallionUrl } from '@/lib/medallions'
import { setupWizardCopy } from './setupWizardCopy'

const emit = defineEmits<{
  close: []
  completed: []
}>()

const { locale } = useLocale()
const router = useRouter()
const settings = useSettingsStore()
const copy = computed(() => setupWizardCopy(locale.value))

interface ProviderPreset {
  id: string
  name: string
  baseUrl: string
  apiFormat: 'openai' | 'anthropic'
  local: boolean
  suggestedModel: string
}

const presets: readonly ProviderPreset[] = [
  { id: 'deepseek', name: 'DeepSeek', baseUrl: 'https://api.deepseek.com/v1', apiFormat: 'openai', local: false, suggestedModel: 'deepseek-chat' },
  { id: 'openai', name: 'OpenAI', baseUrl: 'https://api.openai.com/v1', apiFormat: 'openai', local: false, suggestedModel: 'gpt-4.1-mini' },
  { id: 'openrouter', name: 'OpenRouter', baseUrl: 'https://openrouter.ai/api/v1', apiFormat: 'openai', local: false, suggestedModel: 'anthropic/claude-sonnet-4' },
  { id: 'anthropic', name: 'Anthropic', baseUrl: 'https://api.anthropic.com', apiFormat: 'anthropic', local: false, suggestedModel: 'claude-sonnet-4-20250514' },
  { id: 'ollama', name: 'Ollama', baseUrl: 'http://127.0.0.1:11434/v1', apiFormat: 'openai', local: true, suggestedModel: '' },
  { id: 'lmstudio', name: 'LM Studio', baseUrl: 'http://127.0.0.1:1234/v1', apiFormat: 'openai', local: true, suggestedModel: '' },
]

const step = ref(0)
const selectedPreset = ref<string>('deepseek')
const draft = reactive({
  name: presets[0].name,
  baseUrl: presets[0].baseUrl,
  apiFormat: presets[0].apiFormat as 'openai' | 'anthropic',
  apiKey: '',
  model: presets[0].suggestedModel,
  isLocal: presets[0].local,
})

const fetchedModels = ref<string[]>([])
const fetchingModels = ref(false)
const testing = ref(false)
const saving = ref(false)
const statusError = ref('')
const testPassed = ref(false)
const testReply = ref('')

const stepperSteps = computed(() => [
  { id: 'provider', label: copy.value.stepProvider },
  { id: 'model', label: copy.value.stepModel },
  { id: 'ready', label: copy.value.stepReady },
])

function applyPreset(preset: ProviderPreset) {
  selectedPreset.value = preset.id
  draft.name = preset.name
  draft.baseUrl = preset.baseUrl
  draft.apiFormat = preset.apiFormat
  draft.isLocal = preset.local
  if (preset.suggestedModel) draft.model = preset.suggestedModel
  fetchedModels.value = []
  testPassed.value = false
  statusError.value = ''
}

function goToModelStep() {
  statusError.value = ''
  if (!draft.name.trim() || !draft.baseUrl.trim()) {
    statusError.value = copy.value.needEndpoint
    return
  }
  step.value = 1
}

async function loadModels() {
  statusError.value = ''
  fetchingModels.value = true
  try {
    const res = await settings.fetchProviderModels({
      baseUrl: draft.baseUrl.trim(),
      apiKey: draft.apiKey.trim(),
      apiFormat: draft.apiFormat,
    })
    if (res.ok && Array.isArray(res.models) && res.models.length) {
      fetchedModels.value = res.models
      if (!draft.model.trim()) draft.model = res.models[0]
    } else if (res.error) {
      statusError.value = res.error
    }
  } catch (cause: unknown) {
    statusError.value = errorMessage(cause)
  } finally {
    fetchingModels.value = false
  }
}

async function runConnectionTest() {
  statusError.value = ''
  testPassed.value = false
  testReply.value = ''
  if (!draft.model.trim()) {
    statusError.value = copy.value.needModel
    return
  }
  testing.value = true
  try {
    const result = await settings.testProvider({
      baseUrl: draft.baseUrl.trim(),
      apiKey: draft.apiKey.trim(),
      apiFormat: draft.apiFormat,
      model: draft.model.trim(),
      kind: 'model',
    })
    if (result.ok) {
      testPassed.value = true
      testReply.value = result.response || copy.value.testOk
    } else {
      statusError.value = result.error || copy.value.needModel
    }
  } catch (cause: unknown) {
    statusError.value = errorMessage(cause)
  } finally {
    testing.value = false
  }
}

function buildProviderId(name: string, existingIds: Set<string>): string {
  const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || 'provider'
  if (!existingIds.has(slug)) return slug
  let suffix = 2
  while (existingIds.has(`${slug}_${suffix}`)) suffix += 1
  return `${slug}_${suffix}`
}

async function saveAndFinish() {
  statusError.value = ''
  const chosenModel = draft.model.trim()
  if (!chosenModel) {
    statusError.value = copy.value.needModel
    return
  }
  saving.value = true
  try {
    const currentProviders = Array.isArray(settings.config.ai_providers) ? settings.config.ai_providers : []
    const existingIds = new Set(currentProviders.map(item => item.id))
    const newId = buildProviderId(draft.name.trim(), existingIds)
    const modelSet = Array.from(new Set([chosenModel, ...fetchedModels.value.slice(0, 12)]))
    const capabilities: Record<string, 'chat' | 'image' | 'embedding' | 'tts' | 'asr'> = {}
    for (const modelId of modelSet) capabilities[modelId] = 'chat'

    const nextProviders: AiProviderInput[] = [
      ...currentProviders.map(item => ({
        id: item.id,
        name: item.name,
        base_url: item.base_url,
        api_format: item.api_format,
        models: item.models || [],
        model_capabilities: item.model_capabilities,
      })),
      {
        id: newId,
        name: draft.name.trim(),
        base_url: draft.baseUrl.trim(),
        api_format: draft.apiFormat,
        models: modelSet,
        model_capabilities: capabilities,
      },
    ]

    if (draft.apiKey.trim()) {
      settings.secrets[providerSecretKey(newId)] = draft.apiKey.trim()
    }
    await settings.saveProviders(nextProviders)
    settings.setConfigField('llm_provider_ref', newId)
    settings.setConfigField('model', chosenModel)
    await settings.saveSection(['llm_provider_ref', 'model'])
    step.value = 2
    emit('completed')
  } catch (cause: unknown) {
    statusError.value = errorMessage(cause)
  } finally {
    saving.value = false
  }
}

function goCreateAdventure() {
  emit('close')
  void router.push({ name: 'create' })
}
</script>

<template>
  <Modal :title="copy.title" dialog-class="df-setup-wizard-dialog" @close="emit('close')">
    <div class="df-setup-wizard" data-testid="setup-wizard-modal">
      <p class="df-setup-wizard__sub">{{ copy.subtitle }}</p>
      <DiamondStepper
        :steps="stepperSteps"
        :active-index="step"
        :clickable="step < 2"
        @select="(idx) => { if (idx <= step) step = idx }"
      />

      <div v-if="step === 0" class="df-setup-wizard__stage">
        <div class="df-setup-wizard__label">{{ copy.presetLabel }}</div>
        <div class="df-setup-wizard__presets">
          <button
            v-for="preset in presets"
            :key="preset.id"
            type="button"
            class="df-setup-wizard__preset df-l-tile"
            :class="{ 'is-active': selectedPreset === preset.id }"
            data-df-ui="button"
            :data-testid="`wizard-preset-${preset.id}`"
            @click="applyPreset(preset)"
          >
            <strong>{{ preset.name }}</strong>
            <span>{{ preset.local ? copy.presetLocalTag : copy.presetCloudTag }}</span>
          </button>
        </div>

        <div class="df-setup-wizard__fields">
          <label>
            <span>{{ copy.nameLabel }}</span>
            <input v-model="draft.name" type="text" data-testid="wizard-provider-name" />
          </label>
          <label>
            <span>{{ copy.formatLabel }}</span>
            <select v-model="draft.apiFormat" data-testid="wizard-provider-format">
              <option value="openai">OpenAI Compatible</option>
              <option value="anthropic">Anthropic</option>
            </select>
          </label>
          <label class="df-setup-wizard__wide">
            <span>{{ copy.baseUrlLabel }}</span>
            <input v-model="draft.baseUrl" type="url" data-testid="wizard-provider-url" />
          </label>
          <label class="df-setup-wizard__wide">
            <span>{{ copy.apiKeyLabel }}</span>
            <input
              v-model="draft.apiKey"
              type="password"
              autocomplete="off"
              :placeholder="draft.isLocal ? '' : copy.apiKeyCloudPlaceholder"
              data-testid="wizard-provider-key"
            />
            <small v-if="draft.isLocal">{{ copy.apiKeyLocalHint }}</small>
          </label>
        </div>

        <p v-if="statusError" class="df-setup-wizard__error" role="alert">{{ statusError }}</p>
        <div class="df-setup-wizard__footer">
          <button type="button" @click="emit('close')">{{ copy.close }}</button>
          <button type="button" class="df-setup-wizard__cta" data-df-ui="button" data-testid="wizard-next-step" @click="goToModelStep">
            {{ copy.next }}
          </button>
        </div>
      </div>

      <div v-else-if="step === 1" class="df-setup-wizard__stage">
        <div class="df-setup-wizard__model-bar">
          <label class="df-setup-wizard__wide">
            <span>{{ copy.modelLabel }}</span>
            <input
              v-model="draft.model"
              type="text"
              :placeholder="copy.modelPlaceholder"
              list="df-wizard-models"
              data-testid="wizard-model-input"
            />
            <datalist id="df-wizard-models">
              <option v-for="m in fetchedModels" :key="m" :value="m" />
            </datalist>
          </label>
          <button type="button" :disabled="fetchingModels" data-testid="wizard-fetch-models" @click="loadModels">
            {{ fetchingModels ? copy.fetchingModels : copy.fetchModels }}
          </button>
        </div>

        <div v-if="fetchedModels.length" class="df-setup-wizard__chips">
          <button
            v-for="m in fetchedModels.slice(0, 12)"
            :key="m"
            type="button"
            class="df-setup-wizard__chip"
            :class="{ 'is-active': draft.model === m }"
            @click="draft.model = m"
          >
            {{ m }}
          </button>
        </div>

        <div class="df-setup-wizard__test-row">
          <button type="button" :disabled="testing" data-testid="wizard-test-btn" @click="runConnectionTest">
            {{ testing ? copy.testing : copy.testConnection }}
          </button>
          <span v-if="testPassed" class="df-setup-wizard__ok">{{ testReply || copy.testOk }}</span>
        </div>

        <p v-if="statusError" class="df-setup-wizard__error" role="alert">{{ statusError }}</p>
        <div class="df-setup-wizard__footer">
          <button type="button" @click="step = 0">{{ copy.back }}</button>
          <button
            type="button"
            class="df-setup-wizard__cta"
            data-df-ui="button"
            data-testid="wizard-save-btn"
            :disabled="saving"
            @click="saveAndFinish"
          >
            {{ saving ? copy.saving : copy.saveAndContinue }}
          </button>
        </div>
      </div>

      <div v-else class="df-setup-wizard__stage df-setup-wizard__ready">
        <img :src="medallionUrl('character')" alt="" width="76" height="76" class="df-setup-wizard__crest" />
        <h3>{{ copy.readyTitle }}</h3>
        <p>{{ copy.readyBody }}</p>
        <div class="df-setup-wizard__footer df-setup-wizard__footer--center">
          <button type="button" @click="emit('close')">{{ copy.close }}</button>
          <button type="button" class="df-setup-wizard__cta" data-df-ui="button" @click="goCreateAdventure">
            {{ copy.startAdventure }}
          </button>
        </div>
      </div>
    </div>
  </Modal>
</template>

<style scoped>
.df-setup-wizard {
  display: grid;
  gap: 16px;
  min-width: min(560px, 86vw);
}

.df-setup-wizard__sub {
  margin: 0;
  font-size: 13px;
  color: var(--df-text-muted);
}

.df-setup-wizard__stage {
  display: grid;
  gap: 14px;
}

.df-setup-wizard__label {
  font-size: 12px;
  font-weight: 600;
  color: var(--df-text-secondary);
}

.df-setup-wizard__presets {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

.df-setup-wizard__preset {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
  padding: 10px 12px;
  border-radius: var(--df-radius-md);
  border: 1px solid var(--df-border-soft);
  background: color-mix(in srgb, var(--df-surface-2) 78%, var(--df-surface-1));
  color: var(--df-text);
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease;
}

.df-setup-wizard__preset strong {
  font-family: var(--df-font-title);
  font-size: 13px;
}

.df-setup-wizard__preset span {
  font-size: 11px;
  color: var(--df-text-muted);
}

.df-setup-wizard__preset.is-active {
  border-color: var(--df-accent);
  background: color-mix(in srgb, var(--df-accent) 14%, var(--df-surface-2));
  box-shadow: inset 0 1px 0 rgba(255, 244, 212, 0.2);
}

.df-setup-wizard__fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.df-setup-wizard__fields label,
.df-setup-wizard__model-bar label {
  display: grid;
  gap: 4px;
  font-size: 12px;
  color: var(--df-text-secondary);
}

.df-setup-wizard__fields small {
  font-size: 11px;
  color: var(--df-text-muted);
}

.df-setup-wizard__wide {
  grid-column: 1 / -1;
}

.df-setup-wizard__model-bar {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: end;
  gap: 8px;
}

.df-setup-wizard__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.df-setup-wizard__chip {
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--df-border-soft);
  background: var(--df-surface-2);
  color: var(--df-text-secondary);
  font-size: 11.5px;
  cursor: pointer;
}

.df-setup-wizard__chip.is-active {
  border-color: var(--df-accent);
  background: color-mix(in srgb, var(--df-accent) 16%, var(--df-surface-2));
  color: var(--df-accent-strong);
}

.df-setup-wizard__test-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.df-setup-wizard__ok {
  font-size: 12.5px;
  color: var(--df-success-strong);
}

.df-setup-wizard__error {
  margin: 0;
  font-size: 12.5px;
  color: var(--df-danger-strong);
}

.df-setup-wizard__footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 6px;
  border-top: 1px solid var(--df-border-soft);
}

.df-setup-wizard__footer--center {
  justify-content: center;
  border-top: 0;
}

.df-setup-wizard__cta {
  padding: 8px 18px;
  border-radius: var(--df-radius-md);
  border: 1px solid color-mix(in srgb, var(--df-accent-strong) 78%, #fff);
  background: linear-gradient(180deg, #e7c47a 0%, #c79a48 56%, #a67a2d 100%);
  color: #191206;
  font-family: var(--df-font-title);
  font-size: 13px;
  font-weight: 800;
  cursor: pointer;
  box-shadow: inset 0 1px 0 rgba(255, 248, 224, 0.5), 0 4px 14px rgba(199, 154, 72, 0.28);
}

.df-setup-wizard__cta:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.df-setup-wizard__ready {
  justify-items: center;
  text-align: center;
  padding: 12px 6px;
}

.df-setup-wizard__crest {
  border-radius: 50%;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.4);
}

.df-setup-wizard__ready h3 {
  margin: 0;
  font-family: var(--df-font-title);
  color: var(--df-accent-strong);
}

.df-setup-wizard__ready p {
  margin: 0;
  max-width: 440px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--df-text-muted);
}

@media (max-width: 600px) {
  .df-setup-wizard__presets,
  .df-setup-wizard__fields {
    grid-template-columns: 1fr;
  }
}
</style>

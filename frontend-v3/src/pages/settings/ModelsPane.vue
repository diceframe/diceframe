<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, CheckCircle2, Cpu, Database, Image, Mic, Sparkles, Volume2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import GenerationBudgetsSection from './GenerationBudgetsSection.vue'
import ReasoningEffortSelect from './ReasoningEffortSelect.vue'
import LocalEmbeddingCard from './LocalEmbeddingCard.vue'
import ImagePromptsSection from './ImagePromptsSection.vue'
import LocalKokoroCard from './LocalKokoroCard.vue'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { filterModelsByCapability, type ModelCapability } from '@/utils/providerModels'
import { isModelsSectionDirty } from './settingsDirty'

const { locale, t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()
const saving = ref(false)
const invalidEfforts = ref<Record<string, boolean>>({})

const modelSummaryCards = computed(() => {
  const c = store.config
  const pName = (refId?: string) => providers.value.find(p => p.id === refId)?.name || refId || ''
  return [
    {
      id: 'main',
      label: t('modelCardMain'),
      active: Boolean(c.llm_provider_ref && c.model),
      value: c.model || t('unconfigured'),
      sub: pName(c.llm_provider_ref) || t('modelRoutingChooseProvider'),
      icon: Sparkles,
    },
    {
      id: 'check',
      label: t('modelCardCheck'),
      active: Boolean(c.check_model_enabled && c.check_model),
      value: c.check_model_enabled ? (c.check_model || t('unconfigured')) : t('statusDisabled'),
      sub: c.check_model_enabled ? pName(c.check_provider_ref) : t('modelRoleMain'),
      icon: Cpu,
    },
    {
      id: 'emb',
      label: t('modelCardEmbedding'),
      active: Boolean(c.embedding_enabled),
      value: c.embedding_enabled
        ? (c.embedding_source === 'local' ? t('embeddingLocal') : (c.embedding_model || t('embeddingExternal')))
        : t('statusDisabled'),
      sub: c.embedding_enabled ? (c.embedding_source === 'local' ? t('localServiceTag') : pName(c.embedding_provider_ref)) : t('optional'),
      icon: Database,
    },
    {
      id: 'img',
      label: t('modelCardImage'),
      active: Boolean(c.imagegen_enabled && c.imagegen_model),
      value: c.imagegen_enabled ? (c.imagegen_model || t('unconfigured')) : t('statusDisabled'),
      sub: c.imagegen_enabled ? pName(c.imagegen_provider_ref) : t('optional'),
      icon: Image,
    },
  ]
})

const providers = computed(() => store.config.ai_providers || [])
const openAiProviders = computed(() => providers.value.filter(p => p.api_format === 'openai'))

function providerFormat(providerId?: string): string {
  return providers.value.find(p => p.id === providerId)?.api_format || ''
}

function modelsFor(providerId?: string, capability?: ModelCapability, currentValue?: string): string[] {
  const provider = providers.value.find(p => p.id === providerId)
  const filtered = filterModelsByCapability(provider, capability)
  if (currentValue && !filtered.includes(currentValue) && (provider?.models || []).includes(currentValue)) {
    return [currentValue, ...filtered]
  }
  return filtered
}

function optNum(val: unknown): number | undefined {
  if (val === '' || val === null || val === undefined) return undefined
  const n = Number(val)
  return Number.isFinite(n) ? n : undefined
}

const ANTHROPIC_UNSUPPORTED_EFFORTS = new Set(['none', 'minimal'])

function clearUnsupportedAnthropicEffort(format: string, effort: string | undefined): string {
  if (format.toLowerCase() === 'anthropic' && ANTHROPIC_UNSUPPORTED_EFFORTS.has(String(effort || '').toLowerCase())) {
    return ''
  }
  return effort || ''
}

function hasActiveInvalidEffort(): boolean {
  if (invalidEfforts.value.main) return true
  if (store.config.fallback1_enabled && invalidEfforts.value.fallback1) return true
  if (store.config.fallback2_enabled && invalidEfforts.value.fallback2) return true
  if (store.config.check_model_enabled && invalidEfforts.value.check) return true
  return false
}

watch(() => store.config.llm_provider_ref, (next) => {
  const list = modelsFor(next, 'chat')
  if (next && list.length && store.config.model && !list.includes(store.config.model)) store.config.model = list[0]!
})
watch(() => providerFormat(store.config.llm_provider_ref), (next, prev) => {
  if (!store.loaded || prev === undefined || next === prev) return
  store.config.model_reasoning_effort = clearUnsupportedAnthropicEffort(next, store.config.model_reasoning_effort)
})
watch(() => providerFormat(store.config.fallback1_provider_ref), (next, prev) => {
  if (!store.loaded || prev === undefined || next === prev) return
  store.config.fallback1_reasoning_effort = clearUnsupportedAnthropicEffort(next, store.config.fallback1_reasoning_effort)
})
watch(() => providerFormat(store.config.fallback2_provider_ref), (next, prev) => {
  if (!store.loaded || prev === undefined || next === prev) return
  store.config.fallback2_reasoning_effort = clearUnsupportedAnthropicEffort(next, store.config.fallback2_reasoning_effort)
})
watch(() => providerFormat(store.config.check_provider_ref), (next, prev) => {
  if (!store.loaded || prev === undefined || next === prev) return
  store.config.check_model_reasoning_effort = clearUnsupportedAnthropicEffort(next, store.config.check_model_reasoning_effort)
})

const EDGE_TTS_DEFAULT_VOICES: Record<string, string> = {
  'zh-CN': 'zh-CN-XiaoxiaoNeural',
  en: 'en-US-JennyNeural',
  ja: 'ja-JP-NanamiNeural',
  de: 'de-DE-KatjaNeural',
  ru: 'ru-RU-SvetlanaNeural',
}

function onTtsProviderChange(nextProvider: string) {
  store.config.tts_provider = nextProvider
  if (nextProvider === 'browser' || nextProvider === 'edge-tts' || nextProvider === 'local-kokoro') {
    store.config.tts_provider_ref = ''
  }
  const voice = String(store.config.tts_default_voice || '')
  if (nextProvider === 'edge-tts' && !voice.endsWith('Neural') && !voice.startsWith('archetype:')) {
    store.config.tts_default_voice = EDGE_TTS_DEFAULT_VOICES[locale.value] || 'en-US-JennyNeural'
  } else if (nextProvider === 'local-kokoro' && !voice.startsWith('kokoro:') && !voice.startsWith('archetype:')) {
    store.config.tts_default_voice = 'kokoro:57'
  } else if (nextProvider === 'openai-compatible' && (voice.endsWith('Neural') || voice.startsWith('kokoro:'))) {
    store.config.tts_default_voice = 'alloy'
  }
}

const isDirty = computed(() => store.loaded && isModelsSectionDirty(store.config, store.savedConfig))

async function save(): Promise<boolean> {
  if (hasActiveInvalidEffort()) {
    toast.error(t('reasoningEffortCustomInvalid'))
    return false
  }
  saving.value = true
  try {
    const c = store.config
    await store.savePatch({
      llm_provider_ref: c.llm_provider_ref || '',
      model: c.model || '',
      model_reasoning_effort: c.model_reasoning_effort || '',
      fallback1_enabled: Boolean(c.fallback1_enabled),
      fallback1_provider_ref: c.fallback1_provider_ref || '',
      fallback1_model: c.fallback1_model || '',
      fallback1_reasoning_effort: c.fallback1_reasoning_effort || '',
      fallback2_enabled: Boolean(c.fallback2_enabled),
      fallback2_provider_ref: c.fallback2_provider_ref || '',
      fallback2_model: c.fallback2_model || '',
      fallback2_reasoning_effort: c.fallback2_reasoning_effort || '',
      check_model_enabled: Boolean(c.check_model_enabled),
      check_provider_ref: c.check_provider_ref || '',
      check_model: c.check_model || '',
      check_model_reasoning_effort: c.check_model_reasoning_effort || '',
      embedding_enabled: Boolean(c.embedding_enabled),
      embedding_source: c.embedding_source || 'external',
      embedding_provider_ref: c.embedding_provider_ref || '',
      embedding_model: c.embedding_model || '',
      embedding_custom_mirror_url: String(c.embedding_custom_mirror_url || '').trim(),
      embedding_max_input: optNum(c.embedding_max_input),
      imagegen_enabled: Boolean(c.imagegen_enabled),
      imagegen_provider_ref: c.imagegen_provider_ref || '',
      imagegen_model: c.imagegen_model || '',
      imagegen_auto_scene: Boolean(c.imagegen_auto_scene),
      imagegen_manual_scene: Boolean(c.imagegen_manual_scene),
      imagegen_auto_storyboard: Boolean(c.imagegen_auto_storyboard),
      imagegen_auto_use_manual_prompt: Boolean(c.imagegen_auto_use_manual_prompt),
      imagegen_style_prefix: c.imagegen_style_prefix || '',
      imagegen_manual_rules: c.imagegen_manual_rules || '',
      imagegen_manual_prompt: c.imagegen_manual_prompt || '',
      imagegen_auto_rules: c.imagegen_auto_rules || '',
      imagegen_auto_prompt: c.imagegen_auto_prompt || '',
      imagegen_square_size: c.imagegen_square_size || '',
      imagegen_landscape_size: c.imagegen_landscape_size || '',
      imagegen_quality: c.imagegen_quality || '',
      imagegen_timeout_seconds: optNum(c.imagegen_timeout_seconds),
      tts_provider: c.tts_provider || 'browser',
      tts_provider_ref: c.tts_provider_ref || '',
      tts_model: c.tts_model || '',
      tts_default_voice: c.tts_default_voice || '',
      kokoro_custom_mirror_url: String(c.kokoro_custom_mirror_url || '').trim(),
      asr_provider: c.asr_provider || 'disabled',
      asr_provider_ref: c.asr_provider_ref || '',
      asr_model: c.asr_model || '',
      llm_generation_options: c.llm_generation_options || {},
      context_recent_rounds: optNum(c.context_recent_rounds),
      model_request_timeout_seconds: optNum(c.model_request_timeout_seconds),
      narrative_max_tokens: optNum(c.narrative_max_tokens),
      character_gen_max_tokens: optNum(c.character_gen_max_tokens),
      summary_max_tokens: optNum(c.summary_max_tokens),
      brief_max_tokens: optNum(c.brief_max_tokens),
      analysis_max_tokens: optNum(c.analysis_max_tokens),
      text_gen_max_tokens: optNum(c.text_gen_max_tokens),
    })
    toast.success(t('settingsSaved'))
    return true
  } catch (err) {
    toast.error(errorMessage(err))
    return false
  } finally {
    saving.value = false
  }
}

function discard() {
  store.revertConfig()
}

defineExpose({ isDirty, saving, save, discard })
</script>

<template>
  <div class="space-y-4">
    <!-- 4-Card Model Routing Status Summary + Save Bar -->
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
      <article
        v-for="card in modelSummaryCards"
        :key="card.id"
        class="rounded-xl border p-3.5 space-y-1.5 transition-colors"
        :class="card.active
          ? 'border-[var(--accent-border)] bg-[var(--bg-surface-1)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70'"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-[var(--text-secondary)]">
            <component :is="card.icon" class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ card.label }}</span>
          </span>
          <span class="h-2 w-2 rounded-full" :class="card.active ? 'bg-[var(--success)]' : 'bg-[var(--border-strong)]'" />
        </div>
        <strong class="block text-[13px] font-bold text-[var(--text-primary)] truncate">{{ card.value }}</strong>
        <small class="block text-[11px] text-[var(--text-muted)] truncate">{{ card.sub }}</small>
      </article>
    </div>

    <div
      class="flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-2.5 transition-colors"
      :class="isDirty
        ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]'
        : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]'"
    >
      <span class="inline-flex items-center gap-1.5 text-xs" :class="isDirty ? 'text-[var(--accent-strong)] font-medium' : 'text-[var(--text-secondary)]'">
        <span v-if="isDirty" class="h-2 w-2 rounded-full bg-[var(--accent)] shrink-0" />
        <CheckCircle2 v-else-if="store.config.llm_provider_ref && store.config.model" class="h-3.5 w-3.5 text-[var(--success)]" />
        <span>{{ isDirty ? t('modelRoutingUnsaved') : (store.config.llm_provider_ref && store.config.model ? t('modelConfigSavedBadge') : t('modelRoutingHint')) }}</span>
      </span>
      <DfButton size="sm" variant="primary" :loading="saving" @click="save">
        <Check class="h-3.5 w-3.5" />
        <span>{{ t('modelRoutingSave') }}</span>
      </DfButton>
    </div>

    <!-- Main LLM + Side-by-Side Fallback 1 & 2 + Reasoning Effort -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex items-center gap-2 text-sm font-semibold text-[var(--text-primary)]">
        <Sparkles class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>{{ t('modelRoleMain') }}</span>
      </header>
      <div class="p-4 grid grid-cols-1 md:grid-cols-3 gap-3">
        <div class="space-y-1">
          <label class="text-xs text-[var(--text-secondary)]">{{ t('selectProviderLabel') }}</label>
          <DfSelect v-model="store.config.llm_provider_ref" size="sm">
            <option value="">{{ t('modelRoutingChooseProvider') }}</option>
            <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
          </DfSelect>
        </div>
        <div class="space-y-1">
          <label class="text-xs text-[var(--text-secondary)]">{{ t('model') }}</label>
          <DfSelect v-model="store.config.model" size="sm">
            <option value="">{{ t('modelRoutingChooseModel') }}</option>
            <option v-for="m in modelsFor(store.config.llm_provider_ref, 'chat', store.config.model)" :key="m" :value="m">{{ m }}</option>
          </DfSelect>
        </div>
        <div class="space-y-1">
          <label class="text-xs text-[var(--text-secondary)]">{{ t('reasoningEffortLabel') }}</label>
          <ReasoningEffortSelect v-model="store.config.model_reasoning_effort" :api-format="providerFormat(store.config.llm_provider_ref)" size="sm" @update:invalid="invalidEfforts.main = $event" />
        </div>
      </div>
      <p class="px-4 pb-3 -mt-1 text-[11px] leading-relaxed text-[var(--text-muted)]">{{ t('reasoningEffortHint') }}</p>

      <!-- Fallback 1 & 2 Side-by-Side -->
      <div class="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-[var(--border-subtle)]">
        <div class="p-4 space-y-3">
          <div class="flex items-center justify-between gap-3">
            <strong class="text-[13px] font-medium text-[var(--text-primary)]">{{ t('fallbackSlot1') }}</strong>
            <DfSwitch :model-value="Boolean(store.config.fallback1_enabled)" @update:model-value="store.config.fallback1_enabled = $event" />
          </div>
          <div v-if="store.config.fallback1_enabled" class="space-y-2.5">
            <DfSelect v-model="store.config.fallback1_provider_ref" size="sm">
              <option value="">{{ t('modelRoutingChooseProvider') }}</option>
              <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
            </DfSelect>
            <DfSelect v-model="store.config.fallback1_model" size="sm">
              <option value="">{{ t('modelRoutingChooseModel') }}</option>
              <option v-for="m in modelsFor(store.config.fallback1_provider_ref, 'chat', store.config.fallback1_model)" :key="m" :value="m">{{ m }}</option>
            </DfSelect>
            <ReasoningEffortSelect v-model="store.config.fallback1_reasoning_effort" :api-format="providerFormat(store.config.fallback1_provider_ref)" size="sm" prefix-label @update:invalid="invalidEfforts.fallback1 = $event" />
          </div>
        </div>

        <div class="p-4 space-y-3">
          <div class="flex items-center justify-between gap-3">
            <strong class="text-[13px] font-medium text-[var(--text-primary)]">{{ t('fallbackSlot2') }}</strong>
            <DfSwitch :model-value="Boolean(store.config.fallback2_enabled)" @update:model-value="store.config.fallback2_enabled = $event" />
          </div>
          <div v-if="store.config.fallback2_enabled" class="space-y-2.5">
            <DfSelect v-model="store.config.fallback2_provider_ref" size="sm">
              <option value="">{{ t('modelRoutingChooseProvider') }}</option>
              <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
            </DfSelect>
            <DfSelect v-model="store.config.fallback2_model" size="sm">
              <option value="">{{ t('modelRoutingChooseModel') }}</option>
              <option v-for="m in modelsFor(store.config.fallback2_provider_ref, 'chat', store.config.fallback2_model)" :key="m" :value="m">{{ m }}</option>
            </DfSelect>
            <ReasoningEffortSelect v-model="store.config.fallback2_reasoning_effort" :api-format="providerFormat(store.config.fallback2_provider_ref)" size="sm" prefix-label @update:invalid="invalidEfforts.fallback2 = $event" />
          </div>
        </div>
      </div>
    </section>

    <!-- Check Model & ImageGen -->
    <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
        <header class="px-4 py-3 flex items-center justify-between">
          <span class="inline-flex items-center gap-2 text-sm font-semibold"><Cpu class="h-4 w-4 text-[var(--accent-strong)]" />{{ t('modelRoleCheck') }}</span>
          <DfSwitch :model-value="Boolean(store.config.check_model_enabled)" @update:model-value="store.config.check_model_enabled = $event" />
        </header>
        <div class="p-4 space-y-2.5">
          <DfSelect v-model="store.config.check_provider_ref" size="sm" :disabled="!store.config.check_model_enabled">
            <option value="">{{ t('modelRoutingChooseProvider') }}</option>
            <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
          </DfSelect>
          <DfSelect v-model="store.config.check_model" size="sm" :disabled="!store.config.check_model_enabled">
            <option value="">{{ t('modelRoutingChooseModel') }}</option>
            <option v-for="m in modelsFor(store.config.check_provider_ref, 'chat', store.config.check_model)" :key="m" :value="m">{{ m }}</option>
          </DfSelect>
          <ReasoningEffortSelect v-model="store.config.check_model_reasoning_effort" :api-format="providerFormat(store.config.check_provider_ref)" size="sm" prefix-label :disabled="!store.config.check_model_enabled" @update:invalid="invalidEfforts.check = $event" />
        </div>
      </section>

      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
        <header class="px-4 py-3 flex items-center justify-between">
          <span class="inline-flex items-center gap-2 text-sm font-semibold"><Image class="h-4 w-4 text-[var(--accent-strong)]" />{{ t('modelRoleImagegen') }}</span>
          <DfSwitch :model-value="Boolean(store.config.imagegen_enabled)" @update:model-value="store.config.imagegen_enabled = $event" />
        </header>
        <div class="p-4 space-y-2.5">
          <DfSelect v-model="store.config.imagegen_provider_ref" size="sm" :disabled="!store.config.imagegen_enabled">
            <option value="">{{ t('modelRoutingChooseProvider') }}</option>
            <option v-for="p in openAiProviders" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
          </DfSelect>
          <DfSelect v-model="store.config.imagegen_model" size="sm" :disabled="!store.config.imagegen_enabled">
            <option value="">{{ t('modelRoutingChooseModel') }}</option>
            <option v-for="m in modelsFor(store.config.imagegen_provider_ref, 'image', store.config.imagegen_model)" :key="m" :value="m">{{ m }}</option>
          </DfSelect>
          <ImagePromptsSection />
          <div v-if="store.config.imagegen_enabled" class="flex flex-wrap items-center gap-4 pt-1 text-xs text-[var(--text-secondary)]">
            <label class="inline-flex items-center gap-1.5">
              <DfSwitch :model-value="Boolean(store.config.imagegen_auto_scene)" :label="t('imageAutoScene')" @update:model-value="store.config.imagegen_auto_scene = $event" />
              <span>{{ t('imageAutoScene') }}</span>
            </label>
            <label class="inline-flex items-center gap-1.5">
              <DfSwitch :model-value="Boolean(store.config.imagegen_manual_scene)" :label="t('imageManualScene')" @update:model-value="store.config.imagegen_manual_scene = $event" />
              <span>{{ t('imageManualScene') }}</span>
            </label>
            <label class="inline-flex items-center gap-1.5">
              <DfSwitch :model-value="Boolean(store.config.imagegen_auto_storyboard)" :label="t('imageAutoStoryboard')" @update:model-value="store.config.imagegen_auto_storyboard = $event" />
              <span>{{ t('imageAutoStoryboard') }}</span>
            </label>
          </div>
        </div>
      </section>
    </div>

    <!-- TTS & ASR Engines -->
    <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
        <header class="px-4 py-3 flex items-center gap-2 text-sm font-semibold">
          <Volume2 class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('modelRoleTts') }}</span>
        </header>
        <div class="p-4 space-y-2.5">
          <DfSelect :model-value="store.config.tts_provider || 'browser'" size="sm" @update:model-value="onTtsProviderChange(String($event || 'browser'))">
            <option value="browser">{{ t('ttsProviderBrowser') }}</option>
            <option value="edge-tts">{{ t('ttsProviderEdge') }}</option>
            <option value="local-kokoro">{{ t('ttsProviderLocalKokoro') }}</option>
            <option value="openai-compatible">{{ t('ttsProviderOpenAI') }}</option>
            <option value="gpt-sovits">GPT-SoVITS</option>
          </DfSelect>
          <LocalKokoroCard
            v-if="store.config.tts_provider === 'local-kokoro'"
            :default-voice="String(store.config.tts_default_voice || '')"
          />
          <template v-if="store.config.tts_provider === 'openai-compatible' || store.config.tts_provider === 'gpt-sovits'">
            <DfSelect v-model="store.config.tts_provider_ref" size="sm">
              <option value="">{{ t('modelRoutingChooseProvider') }}</option>
              <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
            </DfSelect>
            <DfSelect v-if="store.config.tts_provider === 'openai-compatible'" v-model="store.config.tts_model" size="sm">
              <option value="">{{ t('modelRoutingChooseModel') }}</option>
              <option v-for="m in modelsFor(store.config.tts_provider_ref, 'tts', store.config.tts_model)" :key="m" :value="m">{{ m }}</option>
            </DfSelect>
          </template>
        </div>
      </section>

      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
        <header class="px-4 py-3 flex items-center gap-2 text-sm font-semibold">
          <Mic class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('modelRoleAsr') }}</span>
        </header>
        <div class="p-4 space-y-2.5">
          <DfSelect v-model="store.config.asr_provider" size="sm">
            <option value="disabled">{{ t('asrProviderDisabled') }}</option>
            <option value="openai-compatible">{{ t('asrProviderOpenAI') }}</option>
          </DfSelect>
          <template v-if="store.config.asr_provider === 'openai-compatible'">
            <DfSelect v-model="store.config.asr_provider_ref" size="sm">
              <option value="">{{ t('modelRoutingChooseProvider') }}</option>
              <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
            </DfSelect>
            <DfSelect v-model="store.config.asr_model" size="sm">
              <option value="">{{ t('modelRoutingChooseModel') }}</option>
              <option v-for="m in modelsFor(store.config.asr_provider_ref, 'asr', store.config.asr_model)" :key="m" :value="m">{{ m }}</option>
            </DfSelect>
          </template>
        </div>
      </section>
    </div>

    <LocalEmbeddingCard />

    <!-- Generation Tuning & Token Budgets -->
    <GenerationBudgetsSection />
  </div>
</template>

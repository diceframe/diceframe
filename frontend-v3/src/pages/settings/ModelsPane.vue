<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Check, CheckCircle2, Cpu, Database, Image, Mic, RefreshCw, Sliders, Sparkles, Volume2, Zap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

const { t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()
const saving = ref(false)
const embeddingModels = ref<Array<Record<string, unknown>>>([])
const embBusy = ref(false)

const REASONING_OPTS = ['', 'none', 'low', 'medium', 'high'] as const

function reasoningLabel(val: string): string {
  if (val === 'none') return t('reasoningNone')
  if (val === 'low') return t('reasoningLow')
  if (val === 'medium') return t('reasoningMedium')
  if (val === 'high') return t('reasoningHigh')
  return t('reasoningDefault')
}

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

async function loadEmbeddingModels() {
  try { embeddingModels.value = (await configApi.embeddingModels()).models || store.config.embedding_model_catalog || [] } catch { embeddingModels.value = store.config.embedding_model_catalog || [] }
}
async function installOrActivateEmb(m: Record<string, unknown>) {
  const id = String(m.id || m.model_id || ''); if (!id) return
  embBusy.value = true
  try {
    if (m.installed) await configApi.activateEmbedding(id); else await configApi.installEmbedding(id)
    await loadEmbeddingModels(); toast.success(t('settingsSaved'))
  } catch (err) { toast.error(errorMessage(err)) } finally { embBusy.value = false }
}
async function testEmbedding() {
  embBusy.value = true
  try {
    const res = await configApi.test('embedding')
    if (res.ok) toast.success(res.message || t('testSucceeded')); else toast.error(res.error || res.message || t('testFailed'))
  } catch (err) { toast.error(errorMessage(err)) } finally { embBusy.value = false }
}
async function rebuildEmbedding() {
  embBusy.value = true
  try { await configApi.rebuildEmbedding(); toast.success(t('rebuildVectorIndex')) } catch (err) { toast.error(errorMessage(err)) } finally { embBusy.value = false }
}

onMounted(() => { void loadEmbeddingModels() })

const providers = computed(() => store.config.ai_providers || [])

function modelsFor(providerId?: string): string[] {
  return providers.value.find(p => p.id === providerId)?.models || []
}

function genOpt<K extends keyof NonNullable<typeof store.config.llm_generation_options>>(key: K): string {
  const val = store.config.llm_generation_options?.[key]
  return val === undefined || val === null ? '' : String(val)
}

function setGenOpt(key: 'temperature' | 'top_p' | 'frequency_penalty' | 'presence_penalty', raw: string) {
  if (!store.config.llm_generation_options) store.config.llm_generation_options = {}
  store.config.llm_generation_options[key] = raw.trim() === '' ? null : Number(raw)
}

function optNum(val: unknown): number | undefined {
  if (val === '' || val === null || val === undefined) return undefined
  const n = Number(val)
  return Number.isFinite(n) ? n : undefined
}

watch(() => store.config.llm_provider_ref, (next) => {
  const list = modelsFor(next)
  if (next && list.length && store.config.model && !list.includes(store.config.model)) store.config.model = list[0]!
})

async function save() {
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
      embedding_max_input: optNum(c.embedding_max_input),
      imagegen_enabled: Boolean(c.imagegen_enabled),
      imagegen_provider_ref: c.imagegen_provider_ref || '',
      imagegen_model: c.imagegen_model || '',
      imagegen_auto_scene: Boolean(c.imagegen_auto_scene),
      imagegen_manual_scene: Boolean(c.imagegen_manual_scene),
      imagegen_auto_storyboard: Boolean(c.imagegen_auto_storyboard),
      imagegen_style_prefix: c.imagegen_style_prefix || '',
      tts_provider: c.tts_provider || 'browser',
      tts_provider_ref: c.tts_provider_ref || '',
      tts_model: c.tts_model || '',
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
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}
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

    <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4 py-2.5">
      <span class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)]">
        <CheckCircle2 v-if="store.config.llm_provider_ref && store.config.model" class="h-3.5 w-3.5 text-[var(--success)]" />
        <span>{{ store.config.llm_provider_ref && store.config.model ? t('modelConfigSavedBadge') : t('modelRoutingHint') }}</span>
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
            <option v-for="m in modelsFor(store.config.llm_provider_ref)" :key="m" :value="m">{{ m }}</option>
          </DfSelect>
        </div>
        <div class="space-y-1">
          <label class="text-xs text-[var(--text-secondary)]">{{ t('reasoningEffortLabel') }}</label>
          <DfSelect v-model="store.config.model_reasoning_effort" size="sm">
            <option v-for="r in REASONING_OPTS" :key="r" :value="r">{{ reasoningLabel(r) }}</option>
          </DfSelect>
        </div>
      </div>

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
              <option v-for="m in modelsFor(store.config.fallback1_provider_ref)" :key="m" :value="m">{{ m }}</option>
            </DfSelect>
            <DfSelect v-model="store.config.fallback1_reasoning_effort" size="sm">
              <option v-for="r in REASONING_OPTS" :key="r" :value="r">{{ t('reasoningEffortLabel') }}: {{ reasoningLabel(r) }}</option>
            </DfSelect>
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
              <option v-for="m in modelsFor(store.config.fallback2_provider_ref)" :key="m" :value="m">{{ m }}</option>
            </DfSelect>
            <DfSelect v-model="store.config.fallback2_reasoning_effort" size="sm">
              <option v-for="r in REASONING_OPTS" :key="r" :value="r">{{ t('reasoningEffortLabel') }}: {{ reasoningLabel(r) }}</option>
            </DfSelect>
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
            <option v-for="m in modelsFor(store.config.check_provider_ref)" :key="m" :value="m">{{ m }}</option>
          </DfSelect>
          <DfSelect v-model="store.config.check_model_reasoning_effort" size="sm" :disabled="!store.config.check_model_enabled">
            <option v-for="r in REASONING_OPTS" :key="r" :value="r">{{ t('reasoningEffortLabel') }}: {{ reasoningLabel(r) }}</option>
          </DfSelect>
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
            <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
          </DfSelect>
          <DfSelect v-model="store.config.imagegen_model" size="sm" :disabled="!store.config.imagegen_enabled">
            <option value="">{{ t('modelRoutingChooseModel') }}</option>
            <option v-for="m in modelsFor(store.config.imagegen_provider_ref)" :key="m" :value="m">{{ m }}</option>
          </DfSelect>
          <div v-if="store.config.imagegen_enabled" class="flex items-center gap-2">
            <DfInput v-model="store.config.imagegen_style_prefix" :placeholder="t('imageStylePrefixPlaceholder')" class="flex-1" />
            <DfButton
              size="xs"
              variant="outline"
              :disabled="!String(store.config.imagegen_style_prefix || '').trim()"
              @click="async () => { try { const r = await configApi.optimizeImagePrompt(String(store.config.imagegen_style_prefix || '')); if (r.optimized_prompt || r.prompt) store.config.imagegen_style_prefix = r.optimized_prompt || r.prompt; toast.success(t('settingsImageOptimize')) } catch (e) { toast.error(errorMessage(e)) } }"
            >
              <Sparkles class="h-3.5 w-3.5" />
              <span>{{ t('settingsImageOptimize') }}</span>
            </DfButton>
          </div>
          <div v-if="store.config.imagegen_enabled" class="flex flex-wrap gap-4 pt-1 text-xs text-[var(--text-secondary)]">
            <label class="inline-flex items-center gap-1.5 cursor-pointer">
              <input v-model="store.config.imagegen_auto_scene" type="checkbox" class="accent-[var(--accent)]" />
              <span>{{ t('imageAutoScene') }}</span>
            </label>
            <label class="inline-flex items-center gap-1.5 cursor-pointer">
              <input v-model="store.config.imagegen_manual_scene" type="checkbox" class="accent-[var(--accent)]" />
              <span>{{ t('imageManualScene') }}</span>
            </label>
            <label class="inline-flex items-center gap-1.5 cursor-pointer">
              <input v-model="store.config.imagegen_auto_storyboard" type="checkbox" class="accent-[var(--accent)]" />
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
          <DfSelect v-model="store.config.tts_provider" size="sm">
            <option value="browser">{{ t('ttsProviderBrowser') }}</option>
            <option value="edge-tts">{{ t('ttsProviderEdge') }}</option>
            <option value="local-kokoro">{{ t('ttsProviderLocalKokoro') }}</option>
            <option value="openai-compatible">{{ t('ttsProviderOpenAI') }}</option>
            <option value="gpt-sovits">GPT-SoVITS</option>
          </DfSelect>
          <template v-if="store.config.tts_provider === 'openai-compatible' || store.config.tts_provider === 'gpt-sovits'">
            <DfSelect v-model="store.config.tts_provider_ref" size="sm">
              <option value="">{{ t('modelRoutingChooseProvider') }}</option>
              <option v-for="p in providers" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
            </DfSelect>
            <DfSelect v-if="store.config.tts_provider === 'openai-compatible'" v-model="store.config.tts_model" size="sm">
              <option value="">{{ t('modelRoutingChooseModel') }}</option>
              <option v-for="m in modelsFor(store.config.tts_provider_ref)" :key="m" :value="m">{{ m }}</option>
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
              <option v-for="m in modelsFor(store.config.asr_provider_ref)" :key="m" :value="m">{{ m }}</option>
            </DfSelect>
          </template>
        </div>
      </section>
    </div>

    <!-- Vector Embedding & Local Embedding Model Manager -->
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
            :loading="embBusy"
            @click="async () => { embBusy = true; try { await configApi.refreshEmbeddingCatalog(); const r = await configApi.embeddingModels(); embeddingModels = r.models || []; toast.success(t('settingsEmbedRefresh')) } catch (e) { toast.error(errorMessage(e)) } finally { embBusy = false } }"
          >
            <span>{{ t('settingsEmbedRefresh') }}</span>
          </DfButton>
          <DfButton size="xs" variant="outline" :loading="embBusy" @click="testEmbedding"><Zap class="h-3.5 w-3.5" /><span>{{ t('testConnection') }}</span></DfButton>
          <DfButton size="xs" variant="outline" :loading="embBusy" @click="rebuildEmbedding"><RefreshCw class="h-3.5 w-3.5" /><span>{{ t('rebuildVectorIndex') }}</span></DfButton>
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
            <option v-for="m in modelsFor(store.config.embedding_provider_ref)" :key="m" :value="m">{{ m }}</option>
          </DfSelect>
          <DfInput
            type="number"
            :placeholder="t('embeddingMaxInputPlaceholder')"
            :model-value="Number(store.config.embedding_max_input || 0)"
            @update:model-value="store.config.embedding_max_input = Number($event) || 0"
          />
        </div>

        <div v-if="embeddingModels.length" class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <div v-for="m in embeddingModels" :key="String(m.id || m.model_id)" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 p-3 flex items-center justify-between gap-2">
            <div class="min-w-0">
              <strong class="block text-xs font-semibold text-[var(--text-primary)] truncate">{{ m.label || m.name || m.id }}</strong>
              <span class="text-[11px] text-[var(--text-muted)]">{{ m.active ? t('ready') : m.installed ? t('installed') : t('embeddingAvailable') }}</span>
            </div>
            <div class="flex items-center gap-1.5">
              <DfButton size="xs" :variant="m.active ? 'accent-soft' : 'outline'" :loading="embBusy" @click="installOrActivateEmb(m)">
                {{ m.active ? t('ready') : m.installed ? t('confirm') : t('install') }}
              </DfButton>
              <DfButton
                v-if="m.installed && !m.active"
                size="xs"
                variant="danger"
                :loading="embBusy"
                @click="async () => { embBusy = true; try { await configApi.uninstallEmbedding(String(m.id || m.model_id)); const r = await configApi.embeddingModels(); embeddingModels = r.models || []; toast.success(t('deleted')) } catch (e) { toast.error(errorMessage(e)) } finally { embBusy = false } }"
              >
                {{ t('settingsEmbedUninstall') }}
              </DfButton>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- Generation Tuning & Token Budgets -->
    <details class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] overflow-hidden">
      <summary class="px-4 py-3.5 text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2 cursor-pointer select-none">
        <Sliders class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>{{ t('generationTuningTitle') }}</span>
      </summary>
      <div class="p-4 pt-2 border-t border-[var(--border-subtle)] grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
        <label class="space-y-1">
          <span class="text-[var(--text-muted)]">{{ t('genTemperature') }}</span>
          <input type="number" step="0.05" :value="genOpt('temperature')" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" @input="setGenOpt('temperature', ($event.target as HTMLInputElement).value)" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-muted)]">{{ t('genTopP') }}</span>
          <input type="number" step="0.05" :value="genOpt('top_p')" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" @input="setGenOpt('top_p', ($event.target as HTMLInputElement).value)" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-muted)]">{{ t('genFreqPenalty') }}</span>
          <input type="number" step="0.1" :value="genOpt('frequency_penalty')" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" @input="setGenOpt('frequency_penalty', ($event.target as HTMLInputElement).value)" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-muted)]">{{ t('genPresPenalty') }}</span>
          <input type="number" step="0.1" :value="genOpt('presence_penalty')" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" @input="setGenOpt('presence_penalty', ($event.target as HTMLInputElement).value)" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-muted)]">{{ t('genRecentRounds') }}</span>
          <input v-model.number="store.config.context_recent_rounds" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-muted)]">{{ t('genTimeoutSec') }}</span>
          <input v-model.number="store.config.model_request_timeout_seconds" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-muted)]">{{ t('genNarrativeTokens') }}</span>
          <input v-model.number="store.config.narrative_max_tokens" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-muted)]">{{ t('genSummaryTokens') }}</span>
          <input v-model.number="store.config.summary_max_tokens" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
        </label>
      </div>
    </details>
  </div>
</template>

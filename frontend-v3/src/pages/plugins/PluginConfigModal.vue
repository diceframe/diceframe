<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { BookOpen, RefreshCw, Settings2, Shield } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { pluginsApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { AiProvider } from '@/api/types'
import { renderMarkdown } from '@/lib/markdown'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import {
  buildPluginConfigPayload,
  formatStringList,
  groupSchemaFields,
  needsSandboxEnableConfirmation,
  parseSchemaFields,
  parseStringList,
  validatePluginConfigFields,
  withSandboxConfirmation,
  type PluginConfigModalState,
  type PluginSchemaField,
} from './pluginConfigSchema'
import PluginSandboxConfirmModal from './PluginSandboxConfirmModal.vue'

export type { PluginConfigModalState }

const props = defineProps<{ config: PluginConfigModalState | null }>()
const emit = defineEmits<{ close: []; saved: [] }>()

const { t, locale } = useAppLocale()
const toast = useToastStore()

const activeTab = ref<'config' | 'docs'>('config')
const localValues = ref<Record<string, unknown>>({})
const rawJson = ref('{}')
const rawMode = ref(false)
const saving = ref(false)
const restarting = ref(false)
const docsLoading = ref(false)
const docsMarkdown = ref('')
const docsLoadedFor = ref('')
const sandboxConfirmOpen = ref(false)
const pendingSandboxPayload = ref<Record<string, unknown> | null>(null)

const sandboxRisk = computed(() => props.config?.riskLevel === 'sandbox')

const effectiveFields = computed(() => {
  const cfg = props.config
  if (!cfg) return []
  return parseSchemaFields(cfg.schema, localValues.value, locale.value)
})

const sections = computed(() => groupSchemaFields(effectiveFields.value))

const permissionSummary = computed(() => {
  const cfg = props.config
  if (!cfg?.permissions.length) return ''
  return cfg.permissions
    .map(perm => cfg.permissionDetails.find(d => d.id === perm)?.description || perm)
    .join('；')
})

async function ensureDocsLoaded(pluginId: string) {
  if (!pluginId || docsLoadedFor.value === `${pluginId}:${locale.value}` || docsLoading.value) return
  docsLoading.value = true
  try {
    const res = await pluginsApi.docs(pluginId, locale.value)
    docsMarkdown.value = res.markdown || res.docs || res.content || ''
    docsLoadedFor.value = `${pluginId}:${locale.value}`
  } catch {
    docsMarkdown.value = ''
  } finally {
    docsLoading.value = false
  }
}

watch(
  () => props.config,
  (cfg) => {
    if (!cfg) return
    const nextValues: Record<string, unknown> = { ...cfg.values }
    for (const field of parseSchemaFields(cfg.schema, nextValues, locale.value)) {
      if (nextValues[field.key] === undefined && field.defaultValue !== undefined) {
        nextValues[field.key] = field.defaultValue
      }
    }
    localValues.value = nextValues
    rawJson.value = cfg.rawJson
    activeTab.value = cfg.initialTab || 'config'
    rawMode.value = effectiveFields.value.length === 0
    docsMarkdown.value = ''
    docsLoadedFor.value = ''
    if (activeTab.value === 'docs' && cfg.hasDocs) {
      void ensureDocsLoaded(cfg.id)
    }
  },
  { immediate: true },
)

watch(activeTab, (tab) => {
  if (tab === 'docs' && props.config?.hasDocs) {
    void ensureDocsLoaded(props.config.id)
  }
})

function compatibleProviders(field: PluginSchemaField): AiProvider[] {
  const list = props.config?.aiProviders || []
  const fmt = String(field.apiFormat || '').trim().toLowerCase()
  return list.filter(p => !fmt || String(p.api_format || '').toLowerCase() === fmt)
}

function providerForModel(field: PluginSchemaField): AiProvider | undefined {
  const refField = field.providerRefField || 'provider_ref'
  const refId = String(localValues.value[refField] || '')
  return (props.config?.aiProviders || []).find(p => p.id === refId)
}

function onProviderChange(key: string, nextId: string) {
  localValues.value[key] = nextId
  for (const field of effectiveFields.value) {
    if (field.optionsSource !== 'provider_models') continue
    if ((field.providerRefField || 'provider_ref') !== key) continue
    const provider = (props.config?.aiProviders || []).find(p => p.id === nextId)
    const curModel = String(localValues.value[field.key] || '')
    if (!provider?.models?.includes(curModel)) {
      localValues.value[field.key] = ''
    }
  }
}

function secretPlaceholder(key: string): string {
  const meta = props.config?.secretMeta?.[key]
  if (meta?.configured) {
    return t('secretConfiguredPlaceholder', { masked: meta.masked || '' })
  }
  return ''
}

function toggleRawMode() {
  if (!rawMode.value) {
    rawJson.value = JSON.stringify(localValues.value, null, 2)
    rawMode.value = true
  } else {
    try {
      const parsed = JSON.parse(rawJson.value || '{}')
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        localValues.value = parsed as Record<string, unknown>
      }
      rawMode.value = false
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }
}

async function submitConfig(payload: Record<string, unknown>) {
  if (!props.config) return
  saving.value = true
  try {
    await pluginsApi.updateConfig(props.config.id, payload)
    toast.success(t('saved'))
    emit('saved')
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

function closeSandboxConfirm() {
  sandboxConfirmOpen.value = false
  pendingSandboxPayload.value = null
}

async function confirmSandboxEnable() {
  const payload = pendingSandboxPayload.value
  if (!payload) return
  closeSandboxConfirm()
  await submitConfig(withSandboxConfirmation(payload))
}

async function save() {
  if (!props.config || saving.value) return
  let payload: Record<string, unknown>
  try {
    if (rawMode.value) {
      const parsed = JSON.parse(rawJson.value || '{}')
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        toast.error(t('requestFailed'))
        return
      }
      payload = parsed as Record<string, unknown>
    } else {
      const validationErr = validatePluginConfigFields(effectiveFields.value, localValues.value, t)
      if (validationErr) {
        toast.error(validationErr)
        return
      }
      payload = buildPluginConfigPayload(effectiveFields.value, localValues.value)
    }
  } catch (err) {
    toast.error(errorMessage(err))
    return
  }
  if (needsSandboxEnableConfirmation({
    riskLevel: props.config.riskLevel,
    initiallyEnabled: props.config.initiallyEnabled,
    nextEnabled: payload.enabled,
  })) {
    pendingSandboxPayload.value = payload
    sandboxConfirmOpen.value = true
    return
  }
  await submitConfig(payload)
}

async function restartNow() {
  if (!props.config || restarting.value) return
  restarting.value = true
  try {
    await pluginsApi.restartPlugin(props.config.id)
    toast.success(t('saved'))
    emit('saved')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    restarting.value = false
  }
}
</script>

<template>
  <DfModal
    :open="Boolean(config)"
    :title="`${config?.name || ''} · ${t('pluginConfig')}`"
    width="max-w-3xl"
    @close="emit('close')"
  >
    <div v-if="config" class="space-y-4 text-xs">
      <!-- Top Tabs (Config / Documentation) + JSON View Toggle -->
      <div class="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-[var(--border-subtle)]">
        <div class="inline-flex items-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-1 gap-1">
          <button
            type="button"
            class="h-7 px-3 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer transition-colors"
            :class="activeTab === 'config' ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] shadow-xs' : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
            @click="activeTab = 'config'"
          >
            <Settings2 class="h-3.5 w-3.5" />
            <span>{{ t('pluginConfig') }}</span>
          </button>
          <button
            v-if="config.hasDocs"
            type="button"
            class="h-7 px-3 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer transition-colors"
            :class="activeTab === 'docs' ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] shadow-xs' : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
            @click="activeTab = 'docs'"
          >
            <BookOpen class="h-3.5 w-3.5" />
            <span>{{ t('guideDocs') }}</span>
          </button>
        </div>
        <button
          v-if="activeTab === 'config'"
          type="button"
          class="text-[11px] text-[var(--accent-strong)] hover:underline cursor-pointer"
          @click="toggleRawMode"
        >
          {{ rawMode ? t('pluginFormView') : t('pluginJsonView') }}
        </button>
      </div>

      <!-- TAB 1: Schema-Driven Config Form -->
      <template v-if="activeTab === 'config'">
        <!-- Permissions Disclosure -->
        <section
          v-if="config.permissions.length"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-1.5"
        >
          <div class="flex items-center gap-1.5 font-semibold text-[var(--accent-strong)]">
            <Shield class="h-3.5 w-3.5" />
            <span>{{ t('permissions') }}</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            <span
              v-for="perm in config.permissions"
              :key="perm"
              class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[10.5px] text-[var(--text-secondary)]"
            >
              {{ perm }}
            </span>
          </div>
          <p v-if="permissionSummary" class="text-[11.5px] text-[var(--text-muted)] leading-relaxed">
            {{ permissionSummary }}
          </p>
        </section>

        <!-- Sandbox mechanics risk disclosure -->
        <section v-if="sandboxRisk" data-testid="plugin-sandbox-notice" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-1.5">
          <div class="flex items-center gap-1.5 font-semibold text-[var(--accent-strong)]">
            <Shield class="h-3.5 w-3.5" />
            <span>{{ t('pluginSandboxRiskTitle') }}</span>
          </div>
          <p class="text-[11.5px] text-[var(--text-muted)] leading-relaxed">{{ t('pluginSandboxRiskNotice') }}</p>
        </section>

        <div v-if="!rawMode && sections.length" class="space-y-5">
          <section v-for="section in sections" :key="section.key" class="space-y-3">
            <h4
              v-if="section.name"
              class="text-xs font-bold uppercase tracking-wide text-[var(--accent-strong)] pb-1 border-b border-[var(--border-subtle)]/70"
            >
              {{ section.name }}
            </h4>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-3.5 items-start">
              <div
                v-for="f in section.fields"
                :key="f.key"
                class="space-y-1 min-w-0"
                :class="f.type === 'array' || f.control === 'string-list' ? 'sm:col-span-2' : ''"
              >
                <!-- Boolean Switch -->
                <div
                  v-if="f.type === 'boolean'"
                  class="flex items-center justify-between gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 px-3 py-2"
                >
                  <span class="font-medium text-[var(--text-primary)]">{{ f.label }}</span>
                  <DfSwitch
                    :model-value="Boolean(localValues[f.key])"
                    :label="f.label"
                    @update:model-value="localValues[f.key] = $event"
                  />
                </div>

                <!-- AI Provider Selector -->
                <DfField
                  v-else-if="f.optionsSource === 'ai_providers'"
                  :for-id="`plugin-config-${f.key}`"
                  :label="f.label"
                  class="space-y-1"
                >
                  <template #default="{ id }">
                    <DfSelect
                      :id="id"
                      size="sm"
                      :model-value="String(localValues[f.key] ?? '')"
                      @update:model-value="onProviderChange(f.key, String($event))"
                    >
                      <option value="">{{ compatibleProviders(f).length ? t('pluginAiProviderSelect') : t('pluginAiProviderEmpty') }}</option>
                      <option v-for="prov in compatibleProviders(f)" :key="prov.id" :value="prov.id">
                        {{ prov.name || prov.id }} · {{ prov.base_url }}
                      </option>
                    </DfSelect>
                  </template>
                </DfField>

                <!-- Provider Model Selector -->
                <DfField
                  v-else-if="f.optionsSource === 'provider_models'"
                  :for-id="`plugin-config-${f.key}`"
                  :label="f.label"
                  class="space-y-1"
                >
                  <template #default="{ id }">
                    <DfSelect
                      :id="id"
                      size="sm"
                      :model-value="String(localValues[f.key] ?? '')"
                      :disabled="!(providerForModel(f)?.models?.length)"
                      @update:model-value="localValues[f.key] = String($event)"
                    >
                      <option value="">{{ providerForModel(f) ? t('pluginProviderModelsEmpty') : t('pluginAiProviderSelectFirst') }}</option>
                      <option v-for="m in (providerForModel(f)?.models || [])" :key="m" :value="m">{{ m }}</option>
                    </DfSelect>
                  </template>
                </DfField>

                <!-- Enum Select -->
                <DfField
                  v-else-if="f.options?.length"
                  :for-id="`plugin-config-${f.key}`"
                  :label="f.label"
                  class="space-y-1"
                >
                  <template #default="{ id }">
                    <DfSelect
                      :id="id"
                      size="sm"
                      :model-value="String(localValues[f.key] ?? f.defaultValue ?? '')"
                      @update:model-value="localValues[f.key] = String($event)"
                    >
                      <option v-for="opt in f.options" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
                    </DfSelect>
                  </template>
                </DfField>

                <!-- String List Textarea -->
                <DfField
                  v-else-if="f.type === 'array' || f.control === 'string-list'"
                  :for-id="`plugin-config-${f.key}`"
                  :label="f.label"
                  class="space-y-1"
                >
                  <template #default="{ id }">
                    <DfTextarea
                      :id="id"
                      rows="3"
                      :model-value="formatStringList(localValues[f.key])"
                      :placeholder="t('arrayInputPlaceholder')"
                      class="rounded-lg py-2 font-mono text-xs"
                      @update:model-value="localValues[f.key] = parseStringList(String($event ?? ''))"
                    />
                  </template>
                </DfField>

                <!-- Text / Number / Secret Input -->
                <DfField v-else :for-id="`plugin-config-${f.key}`" :label="f.label" class="space-y-1">
                  <template #default="{ id }">
                    <DfInput
                      :id="id"
                      :type="f.sensitive ? 'password' : (f.type === 'number' || f.type === 'integer' ? 'number' : 'text')"
                      :placeholder="f.sensitive ? secretPlaceholder(f.key) : ''"
                      :model-value="typeof localValues[f.key] === 'object' && localValues[f.key] !== null ? JSON.stringify(localValues[f.key]) : String(localValues[f.key] ?? '')"
                      @update:model-value="localValues[f.key] = $event"
                    />
                  </template>
                </DfField>

                <p v-if="f.description" class="text-[11px] text-[var(--text-muted)] leading-relaxed">
                  {{ f.description }}
                </p>
              </div>
            </div>
          </section>
        </div>

        <DfTextarea
          v-else
          v-model="rawJson"
          rows="12"
          :aria-label="t('pluginJsonView')"
          class="p-3 font-mono text-xs"
        />

        <p class="text-[11px] text-[var(--text-muted)] pt-1">
          {{ config.hasEntrypoint ? t('pluginRestartHint') : t('declarativePluginHint') }}
        </p>
      </template>

      <!-- TAB 2: Built-in Plugin Guide / README -->
      <template v-else>
        <div class="max-h-[58vh] overflow-y-auto pr-1">
          <p v-if="docsLoading" class="py-10 text-center text-[var(--text-muted)]">{{ t('pluginLoading') }}</p>
          <div v-else-if="docsMarkdown" class="df-prose text-sm" v-html="renderMarkdown(docsMarkdown)" />
          <p v-else class="py-10 text-center text-[var(--text-muted)]">{{ t('pluginNoDocs') }}</p>
        </div>
      </template>
    </div>

    <template #footer>
      <div class="flex flex-wrap items-center justify-between gap-2 w-full">
        <div>
          <DfButton
            v-if="config?.hasEntrypoint && activeTab === 'config'"
            variant="outline"
            :loading="restarting"
            @click="restartNow"
          >
            <RefreshCw class="h-3.5 w-3.5" />
            <span>{{ t('pluginRestart') }}</span>
          </DfButton>
        </div>
        <div class="flex items-center gap-2">
          <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
          <DfButton v-if="activeTab === 'config'" variant="primary" :loading="saving" @click="save">
            {{ t('saveAction') }}
          </DfButton>
        </div>
      </div>
    </template>
  </DfModal>

  <PluginSandboxConfirmModal
    :open="sandboxConfirmOpen"
    :busy="saving"
    @cancel="closeSandboxConfirm"
    @confirm="confirmSandboxEnable"
  />
</template>

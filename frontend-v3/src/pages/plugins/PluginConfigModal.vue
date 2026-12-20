<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { pluginsApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

export interface PluginConfigModalState {
  id: string
  name: string
  schemaFields: Array<{ key: string; label: string; type: string; options?: string[]; sensitive?: boolean }>
  values: Record<string, unknown>
  rawJson: string
  rawMode: boolean
  permissions: string[]
}

const props = defineProps<{ config: PluginConfigModalState | null }>()
const emit = defineEmits<{ close: []; saved: [] }>()

const { t } = useAppLocale()
const toast = useToastStore()

const localValues = ref<Record<string, unknown>>({})
const rawJson = ref('{}')
const rawMode = ref(false)
const saving = ref(false)

const effectiveFields = computed(() => {
  const cfg = props.config
  if (!cfg) return []
  if (cfg.schemaFields.length) return cfg.schemaFields
  return Object.entries(localValues.value)
    .filter(([, val]) => val === null || typeof val !== 'object')
    .map(([key, val]) => ({
      key,
      label: key,
      type: typeof val === 'boolean' ? 'boolean' : typeof val === 'number' ? 'number' : 'string',
      options: undefined as string[] | undefined,
      sensitive: /key|token|secret|password/i.test(key),
    }))
})

watch(
  () => props.config,
  (cfg) => {
    if (!cfg) return
    localValues.value = { ...cfg.values }
    rawJson.value = cfg.rawJson
    const hasPrimitiveValues = Object.values(cfg.values || {}).some(v => v === null || typeof v !== 'object')
    rawMode.value = cfg.schemaFields.length === 0 && !hasPrimitiveValues
  },
  { immediate: true },
)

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

async function save() {
  if (!props.config || saving.value) return
  saving.value = true
  try {
    let payload: Record<string, unknown>
    if (rawMode.value) {
      payload = JSON.parse(rawJson.value || '{}') as Record<string, unknown>
    } else {
      payload = { ...localValues.value }
      for (const f of effectiveFields.value) {
        const v = payload[f.key]
        if ((f.type === 'number' || f.type === 'integer') && typeof v === 'string' && v.trim() !== '') {
          const n = Number(v)
          if (Number.isFinite(n)) payload[f.key] = f.type === 'integer' ? Math.trunc(n) : n
        } else if ((f.type === 'array' || f.type === 'object') && typeof v === 'string' && v.trim()) {
          payload[f.key] = JSON.parse(v)
        }
      }
    }
    await pluginsApi.updateConfig(props.config.id, payload)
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
  <DfModal :open="Boolean(config)" :title="`${config?.name || ''} · ${t('pluginConfig')}`" width="max-w-lg" @close="emit('close')">
    <div v-if="config" class="space-y-3 text-xs">
      <div class="flex justify-end">
        <button type="button" class="text-[11px] text-[var(--accent-strong)] underline cursor-pointer" @click="toggleRawMode">
          {{ rawMode ? t('pluginFormView') : t('pluginJsonView') }}
        </button>
      </div>
      <template v-if="!rawMode && effectiveFields.length">
        <div v-for="f in effectiveFields" :key="f.key" class="space-y-1">
          <div v-if="f.type === 'boolean'" class="flex items-center justify-between">
            <label>{{ f.label }}</label>
            <DfSwitch :model-value="Boolean(localValues[f.key])" @update:model-value="localValues[f.key] = $event" />
          </div>
          <template v-else-if="f.options?.length">
            <label>{{ f.label }}</label>
            <select v-model="localValues[f.key]" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2">
              <option v-for="opt in f.options" :key="opt" :value="opt">{{ opt }}</option>
            </select>
          </template>
          <template v-else>
            <label>{{ f.label }}</label>
            <DfInput
              :type="f.sensitive ? 'password' : (f.type === 'number' || f.type === 'integer' ? 'number' : 'text')"
              :model-value="typeof localValues[f.key] === 'object' && localValues[f.key] !== null ? JSON.stringify(localValues[f.key]) : String(localValues[f.key] ?? '')"
              @update:model-value="localValues[f.key] = $event"
            />
          </template>
        </div>
      </template>
      <textarea v-else v-model="rawJson" rows="10" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono text-xs text-[var(--text-primary)] outline-none" />
    </div>
    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="saving" @click="save">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>
</template>

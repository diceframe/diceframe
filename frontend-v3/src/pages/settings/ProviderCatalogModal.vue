<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, Plus, RefreshCw, Search } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import type { AiProvider } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import {
  groupModelsByVendor,
  isReasoningModel,
  modelCapability,
  type ModelCapability,
} from '@/utils/providerModels'

type CatalogFilter = 'all' | ModelCapability

const props = defineProps<{
  open: boolean
  provider: AiProvider | null
  models: string[]
  loading: boolean
}>()

const emit = defineEmits<{
  close: []
  refresh: []
  toggle: [model: string]
  addCustom: [model: string]
  addAll: [models: string[]]
}>()

const { t } = useAppLocale()
const search = ref('')
const filter = ref<CatalogFilter>('all')
const customModel = ref('')

watch(() => [props.open, props.provider?.id] as const, ([isOpen]) => {
  if (!isOpen) return
  search.value = ''
  filter.value = 'all'
  customModel.value = ''
})

function capOf(model: string): ModelCapability {
  return modelCapability(model, props.provider?.model_capabilities?.[model])
}

const filteredModels = computed(() => {
  const q = search.value.trim().toLowerCase()
  return props.models.filter(m =>
    (!q || m.toLowerCase().includes(q)) && (filter.value === 'all' || capOf(m) === filter.value),
  )
})

const groups = computed(() => groupModelsByVendor(filteredModels.value, t('providerOtherModels')))

const filters = computed(() => {
  const defs: Array<{ id: CatalogFilter; label: string }> = [
    { id: 'all', label: t('modelPickerAll') },
    { id: 'chat', label: t('modelCapabilityChat') },
    { id: 'image', label: t('modelCapabilityImage') },
    { id: 'embedding', label: t('modelCapabilityEmbedding') },
    { id: 'tts', label: t('modelCapabilityTts') },
    { id: 'asr', label: t('modelCapabilityAsr') },
  ]
  return defs.map(item => ({
    ...item,
    count: item.id === 'all' ? props.models.length : props.models.filter(m => capOf(m) === item.id).length,
  }))
})

function capabilityLabels(model: string): string[] {
  const override = props.provider?.model_capabilities?.[model]
  const cap = capOf(model)
  const labels = [override ? t('modelCapabilityManualOverride') : t('modelCapabilityAuto')]
  if (cap === 'image') labels.push(t('modelCapabilityImage'))
  else if (cap === 'embedding') labels.push(t('modelCapabilityEmbedding'))
  else if (cap === 'tts') labels.push(t('modelCapabilityTts'))
  else if (cap === 'asr') labels.push(t('modelCapabilityAsr'))
  else {
    labels.push(t('modelCapabilityChat'))
    if (isReasoningModel(model)) labels.push(t('modelCapabilityReasoning'))
  }
  return labels
}

function isSelected(model: string): boolean {
  return Boolean(props.provider?.models.includes(model))
}

function submitCustom() {
  const m = customModel.value.trim()
  if (!m) return
  emit('addCustom', m)
  customModel.value = ''
}
</script>

<template>
  <DfModal
    :open="open"
    :title="t('providerCatalogTitle', { name: provider?.name || provider?.id || '' })"
    width="max-w-2xl"
    @close="emit('close')"
  >
    <div class="space-y-3">
      <div class="flex flex-wrap items-center gap-2">
        <div class="relative flex-1 min-w-[200px]">
          <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            v-model="search"
            type="search"
            :placeholder="t('modelPickerSearch')"
            class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
          />
        </div>
        <DfButton size="sm" variant="outline" :loading="loading" :disabled="!provider" @click="emit('refresh')">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('providerRefreshCatalog') }}</span>
        </DfButton>
      </div>

      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="item in filters"
          :key="item.id"
          type="button"
          class="px-2.5 py-1 rounded-lg text-xs border cursor-pointer transition-colors"
          :class="filter === item.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="filter = item.id"
        >
          {{ item.label }} <span class="opacity-70 font-mono ml-0.5">{{ item.count }}</span>
        </button>
      </div>

      <div class="max-h-[360px] overflow-y-auto space-y-3 pr-1">
        <section v-for="group in groups" :key="group.name" class="space-y-1.5">
          <header class="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] px-1">
            <span>{{ group.name }}</span>
            <span class="font-mono">{{ group.models.length }}</span>
          </header>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
            <button
              v-for="modelName in group.models"
              :key="modelName"
              type="button"
              class="flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-left cursor-pointer transition-colors"
              :class="isSelected(modelName)
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 text-[var(--text-primary)] hover:border-[var(--border-strong)]'"
              @click="emit('toggle', modelName)"
            >
              <span class="min-w-0 flex-1">
                <strong class="block text-xs font-mono truncate">{{ modelName }}</strong>
                <small class="block text-[10.5px] text-[var(--text-muted)] truncate">{{ capabilityLabels(modelName).join(' · ') }}</small>
              </span>
              <Check v-if="isSelected(modelName)" class="h-3.5 w-3.5 shrink-0" />
              <Plus v-else class="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />
            </button>
          </div>
        </section>
        <p v-if="!groups.length" class="py-10 text-center text-xs text-[var(--text-muted)]">{{ t('modelPickerEmpty') }}</p>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-[var(--border-subtle)]">
        <div class="flex items-center gap-2 flex-1 min-w-[200px]">
          <DfInput v-model="customModel" :placeholder="t('providerModelPlaceholder')" @keydown.enter.prevent="submitCustom" />
          <DfButton size="sm" variant="outline" :disabled="!customModel.trim()" @click="submitCustom">
            {{ t('providerAddModel') }}
          </DfButton>
        </div>
        <DfButton size="sm" variant="primary" :disabled="!filteredModels.length" @click="emit('addAll', filteredModels)">
          {{ t('providerAddAllModels') }} ({{ filteredModels.length }})
        </DfButton>
      </div>
    </div>
  </DfModal>
</template>

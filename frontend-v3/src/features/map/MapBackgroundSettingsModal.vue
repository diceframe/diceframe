<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Image as ImageIcon, Sparkles, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import {
  BUILTIN_MAP_BACKGROUNDS,
  MAP_BACKGROUND_ACCEPT,
  mapApi,
  mapBackgroundChoice,
  validateMapBackgroundFile,
} from '@/api/modules/map'
import type { MapBackgroundOption, MapData } from './types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  open: boolean
  gameKey: string
  map: MapData | null
}>()

const emit = defineEmits<{
  close: []
  saved: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const choice = ref('auto')
const file = ref<File | null>(null)
const filePreviewUrl = ref('')
const busy = ref(false)
const generating = ref(false)
const generationPrompt = ref('')
const generatedAssetId = ref('')
const generatedThumbUrl = ref('')

const options = computed<MapBackgroundOption[]>(() => {
  const fromServer = props.map?.background_options || []
  if (fromServer.length) return fromServer
  return [
    { id: 'auto', kind: 'auto', name: t('mapBgAuto') },
    { id: 'none', kind: 'none', name: t('mapBgNone') },
    ...BUILTIN_MAP_BACKGROUNDS.map(b => ({
      id: `builtin:${b.id}`,
      kind: 'builtin' as const,
      name: b.id,
      url: b.url,
    })),
  ]
})

function revokeUrls() {
  if (filePreviewUrl.value.startsWith('blob:')) URL.revokeObjectURL(filePreviewUrl.value)
  filePreviewUrl.value = ''
  if (generatedThumbUrl.value.startsWith('blob:')) URL.revokeObjectURL(generatedThumbUrl.value)
  generatedThumbUrl.value = ''
}

function optionValue(opt: MapBackgroundOption): string {
  if (opt.selection) return mapBackgroundChoice(opt.selection)
  if (opt.id.includes(':') || opt.id === 'auto' || opt.id === 'none') return opt.id
  if (opt.kind === 'builtin') return `builtin:${opt.id}`
  if (opt.kind === 'plugin') return `plugin-map:${opt.id}`
  if (opt.kind === 'upload') return `upload:${opt.id}`
  if (opt.kind === 'generated') return `generated:${opt.id}`
  return opt.id
}

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const picked = input.files?.[0]
  if (!picked) return
  try {
    validateMapBackgroundFile(picked)
    if (filePreviewUrl.value.startsWith('blob:')) URL.revokeObjectURL(filePreviewUrl.value)
    file.value = picked
    filePreviewUrl.value = URL.createObjectURL(picked)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    input.value = ''
  }
}

async function generateBackground() {
  const prompt = generationPrompt.value.trim()
  if (!prompt || !props.gameKey || generating.value || busy.value) return
  generating.value = true
  try {
    const res = await mapApi.generateMapBackground(props.gameKey, prompt)
    generatedAssetId.value = res.asset_id
    choice.value = `generated:${res.asset_id}`
    file.value = null
    if (generatedThumbUrl.value.startsWith('blob:')) URL.revokeObjectURL(generatedThumbUrl.value)
    generatedThumbUrl.value = await mapApi.fetchGeneratedImageBlobUrl(props.gameKey, res.asset_id).catch(() => '')
    toast.success(t('mapBackgroundGenerated'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    generating.value = false
  }
}

async function save() {
  if (!props.gameKey || busy.value) return
  busy.value = true
  try {
    await mapApi.updateGameMapBackground(props.gameKey, choice.value, file.value)
    toast.success(t('mapBackgroundSaved'))
    emit('saved')
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return
    revokeUrls()
    choice.value = mapBackgroundChoice(props.map?.background_selection)
    file.value = null
    generatedAssetId.value = props.map?.background_selection?.kind === 'generated'
      ? String(props.map.background_selection.asset_id || '')
      : ''
  },
  { immediate: true },
)

onBeforeUnmount(revokeUrls)
</script>

<template>
  <DfModal :open="open" :title="t('mapBackgroundManage')" width="max-w-xl" @close="!busy && emit('close')">
    <div class="space-y-4 text-xs">
      <!-- Built-in / Plugin / Auto / None Presets -->
      <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
        <button
          v-for="opt in options"
          :key="optionValue(opt)"
          type="button"
          class="rounded-xl border p-2 text-left transition-colors cursor-pointer space-y-1.5"
          :class="!file && choice === optionValue(opt)
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/50'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 hover:border-[var(--border-default)]'"
          @click="choice = optionValue(opt); file = null"
        >
          <div class="h-14 rounded-lg overflow-hidden bg-[var(--bg-surface-1)] grid place-items-center">
            <img v-if="opt.url" :src="opt.url" :alt="opt.name" class="h-full w-full object-cover" />
            <ImageIcon v-else class="h-4 w-4 text-[var(--text-muted)]" />
          </div>
          <p class="font-medium text-[var(--text-primary)] truncate">{{ opt.name }}</p>
          <p v-if="opt.plugin_name" class="text-[10px] text-[var(--text-muted)] truncate">{{ opt.plugin_name }}</p>
        </button>
      </div>

      <!-- Upload Custom Background Image -->
      <div class="rounded-xl border border-dashed border-[var(--border-default)] bg-[var(--bg-surface-2)]/40 p-3 flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2.5 min-w-0">
          <img v-if="filePreviewUrl" :src="filePreviewUrl" alt="" class="h-10 w-16 rounded-lg object-cover border border-[var(--border-subtle)]" />
          <div class="min-w-0">
            <p class="font-medium text-[var(--text-primary)] truncate">{{ file?.name || t('mapBgUploadLabel') }}</p>
            <p class="text-[11px] text-[var(--text-muted)]">{{ t('mapBgUploadHint') }}</p>
          </div>
        </div>
        <label class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--accent-border)] cursor-pointer">
          <Upload class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('mapBgPickImage') }}</span>
          <input type="file" :accept="MAP_BACKGROUND_ACCEPT" class="hidden" :disabled="busy" @change="onFileChange" />
        </label>
      </div>

      <!-- AI Generate Map Background -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-2">
        <p class="font-semibold text-[var(--text-secondary)] flex items-center gap-1.5">
          <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('generateMapBackground') }}</span>
        </p>
        <div class="flex items-center gap-2">
          <DfInput v-model="generationPrompt" :placeholder="t('mapGenerationPrompt')" class="flex-1" />
          <DfButton size="xs" variant="accent-soft" :loading="generating" :disabled="!generationPrompt.trim() || busy" @click="generateBackground">
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('generateMapBackground') }}</span>
          </DfButton>
        </div>
        <img v-if="generatedThumbUrl" :src="generatedThumbUrl" alt="" class="h-20 w-36 rounded-lg object-cover border border-[var(--accent-border)]" />
      </div>
    </div>

    <template #footer>
      <DfButton variant="ghost" :disabled="busy" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="busy" @click="save">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ImagePlus, RotateCcw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import { MAP_BACKGROUND_ACCEPT, uploadMapBackground, validateMapBackgroundFile } from '@/api/mapBackgrounds'
import type { TacticalSceneProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { mapBackgroundAssetRef } from './tacticalBackground'

const props = withDefaults(defineProps<{
  scene: TacticalSceneProjection | null
  gameKey: string
  previewUrl?: string
  defaultUrl?: string
  disabled?: boolean
}>(), {
  previewUrl: '',
  defaultUrl: '',
  disabled: false,
})

const emit = defineEmits<{
  applied: [patch: Record<string, unknown>]
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const open = ref(false)
const busy = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)
const picked = ref<File | null>(null)
const localPreview = ref('')
const hasBackground = computed(() => Boolean(props.scene?.background))

function clearPicked() {
  picked.value = null
  if (localPreview.value.startsWith('blob:')) URL.revokeObjectURL(localPreview.value)
  localPreview.value = ''
}

function close() {
  if (busy.value) return
  open.value = false
  clearPicked()
}

watch(() => props.scene?.canonical_id, () => { open.value = false; clearPicked() })
onBeforeUnmount(clearPicked)

function onPick(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (!file) return
  try {
    validateMapBackgroundFile(file)
  } catch {
    toast.error(t('mapBackgroundInvalidFile'))
    return
  }
  clearPicked()
  picked.value = file
  localPreview.value = URL.createObjectURL(file)
}

async function applyUpload() {
  if (!picked.value || busy.value) return
  busy.value = true
  try {
    const uploaded = await uploadMapBackground(picked.value)
    const assetId = String(uploaded.asset_id || '')
    if (uploaded.kind !== 'upload' || !assetId) throw new Error(t('requestFailed'))
    emit('applied', { background: mapBackgroundAssetRef(assetId) })
    toast.success(t('tacticalBackdropApplied'))
    open.value = false
    clearPicked()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

function useDefault() {
  if (busy.value) return
  emit('applied', { background: null })
  toast.success(t('tacticalBackdropReset'))
  open.value = false
  clearPicked()
}
</script>

<template>
  <button
    type="button"
    :disabled="disabled || !scene"
    class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] disabled:opacity-50 cursor-pointer"
    :title="t('tacticalBackdropBtn')"
    data-testid="tactical-backdrop-btn"
    @click="open = true"
  >
    <ImagePlus class="h-3.5 w-3.5" />
    <span class="hidden xl:inline">{{ t('tacticalBackdropBtn') }}</span>
  </button>

  <DfModal :open="open" :title="t('tacticalBackdropTitle')" width="max-w-lg" @close="close">
    <input ref="fileInput" type="file" :accept="MAP_BACKGROUND_ACCEPT" class="hidden" @change="onPick">
    <div class="space-y-4">
      <div class="relative aspect-video rounded-xl overflow-hidden border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]">
        <img v-if="localPreview || previewUrl || defaultUrl" :src="localPreview || previewUrl || defaultUrl" alt="" class="w-full h-full object-cover">
      </div>
      <p class="text-xs leading-relaxed text-[var(--text-secondary)]">{{ t('tacticalBackdropHint') }}</p>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton size="sm" variant="outline" :disabled="busy" @click="fileInput?.click()">
          <ImagePlus class="h-4 w-4" />
          <span>{{ t('tacticalBackdropPick') }}</span>
        </DfButton>
        <span v-if="picked" class="text-xs text-[var(--text-muted)] truncate">{{ t('mapBackgroundNewUpload', { name: picked.name }) }}</span>
      </div>
    </div>
    <template #footer>
      <DfButton variant="ghost" :disabled="busy" @click="close">{{ t('cancel') }}</DfButton>
      <DfButton variant="outline" :disabled="busy || !hasBackground" @click="useDefault">
        <RotateCcw class="h-3.5 w-3.5" />
        <span>{{ t('tacticalBackdropUseDefault') }}</span>
      </DfButton>
      <DfButton variant="primary" :loading="busy" :disabled="!picked || busy" @click="applyUpload">{{ t('tacticalBackdropApply') }}</DfButton>
    </template>
  </DfModal>
</template>

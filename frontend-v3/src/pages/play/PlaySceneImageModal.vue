<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ImagePlus, RotateCcw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { gamesApi } from '@/api/endpoints'
import { fileToBase64, SCENE_IMAGE_ACCEPT } from '@/api/sceneImages'
import { errorMessage } from '@/api/client'
import type { GameDetail, SceneImageRef } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  open: boolean
  game: GameDetail | null
  previewUrl?: string
}>()

const emit = defineEmits<{
  close: []
  saved: [ref: SceneImageRef]
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const fileInput = ref<HTMLInputElement | null>(null)
const draftFile = ref<File | null>(null)
const localPreview = ref('')
const busy = ref(false)

const isCustom = computed(() => {
  const kind = String(props.game?.scene_image?.kind || '')
  return Boolean(kind) && kind !== 'builtin'
})

function clearDraft() {
  draftFile.value = null
  if (localPreview.value.startsWith('blob:')) URL.revokeObjectURL(localPreview.value)
  localPreview.value = ''
}

watch(() => [props.open, props.game?.game_key], () => {
  if (!props.open) clearDraft()
})
onBeforeUnmount(clearDraft)

function onPick(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  if (localPreview.value.startsWith('blob:')) URL.revokeObjectURL(localPreview.value)
  draftFile.value = file
  localPreview.value = URL.createObjectURL(file)
  ;(e.target as HTMLInputElement).value = ''
}

async function save(useDefault = false) {
  if (!props.game || busy.value) return
  if (!useDefault && !draftFile.value) return
  busy.value = true
  try {
    const payload = useDefault || !draftFile.value
      ? { use_default: true }
      : { file_data: await fileToBase64(draftFile.value), file_name: draftFile.value.name }
    const res = await gamesApi.setSceneImage(props.game.game_key, payload)
    if (!res.ok || !res.scene_image) throw new Error(res.error || t('operationFailed'))
    toast.success(t('sceneImageSaved'))
    emit('saved', res.scene_image)
    clearDraft()
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <DfModal :open="open" :title="t('sceneImageTitle')" :subtitle="game?.world_name || game?.game_key" width="max-w-lg" @close="emit('close')">
    <input ref="fileInput" type="file" :accept="SCENE_IMAGE_ACCEPT" class="hidden" @change="onPick">
    <div class="space-y-4">
      <div class="relative aspect-video rounded-xl overflow-hidden border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]">
        <img v-if="localPreview || previewUrl" :src="localPreview || previewUrl" alt="" class="w-full h-full object-cover">
        <span class="absolute top-2 left-2 px-2 py-0.5 rounded-full bg-[var(--bg-canvas)]/75 backdrop-blur text-[10.5px] font-semibold text-[var(--text-primary)]">
          {{ isCustom ? t('sceneImageCustomBadge') : t('sceneImageDefaultBadge') }}
        </span>
      </div>
      <p class="text-xs leading-relaxed text-[var(--text-secondary)]">{{ t('sceneImageHint') }}</p>
      <p class="text-[11px] leading-relaxed text-[var(--text-muted)]">{{ t('sceneImageGmHint') }}</p>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton size="sm" variant="outline" :disabled="busy" @click="fileInput?.click()">
          <ImagePlus class="h-4 w-4" />
          <span>{{ t('sceneImageUpload') }}</span>
        </DfButton>
        <DfButton size="sm" variant="ghost" :loading="busy" @click="save(true)">
          <RotateCcw class="h-4 w-4" />
          <span>{{ t('sceneImageUseDefault') }}</span>
        </DfButton>
      </div>
    </div>
    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="busy" :disabled="!draftFile" @click="save(false)">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { MapPin, Send, Trash2 } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { useAppLocale } from '@/lib/i18n'

const MAX_IMAGE_BYTES = 8 * 1024 * 1024
const ACCEPTED_TYPES = ['image/jpeg', 'image/png', 'image/webp']

const props = withDefaults(defineProps<{
  open: boolean
  submitting?: boolean
}>(), {
  submitting: false,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  close: []
  submit: [payload: { content: string; location: string; photo_data: string }]
}>()

const { t } = useAppLocale()
const content = ref('')
const location = ref('')
const photoFile = ref<File | null>(null)
const photoDataUrl = ref('')
const errorText = ref('')

function resetDraft() {
  content.value = ''
  location.value = ''
  photoFile.value = null
  photoDataUrl.value = ''
  errorText.value = ''
}

watch(() => props.open, (isOpen) => {
  if (!isOpen) resetDraft()
})

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(new Error(String(t('socialPhone.photoReadFailed'))))
    reader.readAsDataURL(file)
  })
}

async function onFileChange(file: File | null) {
  errorText.value = ''
  photoFile.value = file
  photoDataUrl.value = ''
  if (!file) return
  if (!ACCEPTED_TYPES.includes(file.type)) {
    errorText.value = String(t('socialPhone.photoTypeInvalid'))
    photoFile.value = null
    return
  }
  if (file.size > MAX_IMAGE_BYTES) {
    errorText.value = String(t('socialPhone.photoSizeInvalid'))
    photoFile.value = null
    return
  }
  try {
    photoDataUrl.value = await readFileAsDataUrl(file)
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : String(t('socialPhone.photoReadFailed'))
    photoFile.value = null
  }
}

function clearPhoto() {
  photoFile.value = null
  photoDataUrl.value = ''
  errorText.value = ''
}

function onOpenChange(next: boolean) {
  emit('update:open', next)
  if (!next) emit('close')
}

function onSubmit() {
  const cleanContent = content.value.trim()
  if (!cleanContent || props.submitting) return
  emit('submit', {
    content: cleanContent,
    location: location.value.trim(),
    photo_data: photoDataUrl.value,
  })
}
</script>

<template>
  <DfModal
    :open="open"
    width="max-w-lg"
    :title="t('socialPhone.composeMomentTitle')"
    :subtitle="t('socialPhone.composeMomentSubtitle')"
    :dismissible="!submitting"
    @update:open="onOpenChange"
    @close="emit('close')"
  >
    <form id="social-phone-compose-form" class="space-y-4" @submit.prevent="onSubmit">
      <DfAlert v-if="errorText" variant="danger">
        {{ errorText }}
      </DfAlert>

      <DfField :label="t('socialPhone.momentContentLabel')" required>
        <DfTextarea
          v-model="content"
          :rows="4"
          :disabled="submitting"
          :placeholder="t('socialPhone.momentContentPlaceholder')"
          data-testid="phone-moment-content-input"
        />
      </DfField>

      <DfField :label="t('socialPhone.momentLocationLabel')">
        <div class="relative flex items-center">
          <MapPin class="pointer-events-none absolute left-3 h-4 w-4 text-[var(--text-muted)]" aria-hidden="true" />
          <DfInput
            v-model="location"
            :disabled="submitting"
            :placeholder="t('socialPhone.momentLocationPlaceholder')"
            class="pl-9"
            data-testid="phone-moment-location-input"
          />
        </div>
      </DfField>

      <DfField :label="t('socialPhone.momentPhotoLabel')">
        <DfFilePicker
          accept="image/jpeg,image/png,image/webp"
          :file="photoFile"
          :disabled="submitting"
          :button-label="t('socialPhone.momentPhotoPickBtn')"
          :placeholder="t('socialPhone.momentPhotoHint')"
          @change="onFileChange"
        />
        <div
          v-if="photoDataUrl"
          class="relative mt-2.5 overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50"
        >
          <img
            :src="photoDataUrl"
            :alt="t('socialPhone.momentPhotoPreviewAlt')"
            class="max-h-52 w-full object-cover"
          >
          <DfButton
            size="xs"
            variant="danger"
            class="absolute right-2 top-2"
            :aria-label="t('socialPhone.removePhotoBtn')"
            @click="clearPhoto"
          >
            <Trash2 class="h-3.5 w-3.5" aria-hidden="true" />
          </DfButton>
        </div>
      </DfField>
    </form>

    <template #footer>
      <DfButton
        size="sm"
        variant="ghost"
        :disabled="submitting"
        @click="onOpenChange(false)"
      >
        {{ t('socialPhone.cancelBtn') }}
      </DfButton>
      <DfButton
        type="submit"
        form="social-phone-compose-form"
        size="sm"
        variant="primary"
        :loading="submitting"
        :disabled="!content.trim() || submitting"
        data-testid="phone-moment-submit-btn"
      >
        <Send class="h-3.5 w-3.5" aria-hidden="true" />
        <span>{{ t('socialPhone.publishMomentBtn') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>

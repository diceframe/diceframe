<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Image as ImageIcon, Mic2, Sparkles, Trash2 } from 'lucide-vue-next'
import VoicePicker from '@/components/common/VoicePicker.vue'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTabs, { type DfTabItem } from '@/components/ui/DfTabs.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { gamesApi } from '@/api/modules/games'
import {
  MAX_STANDING_PORTRAIT_BYTES,
  STANDING_PORTRAIT_ACCEPT,
  resolveStandingPortraitUrl,
  standingPortraitsApi,
  type CanonicalEmotion,
  type Live2dControlPolicy,
  type StandingPortraitDraftPayload,
  type StandingPortraitExpressions,
  type StandingPortraitRef,
} from '@/api/modules/standingPortraits'
import { useAppLocale } from '@/lib/i18n'
import ExpressionGrid from './ExpressionGrid.vue'
import PortraitMattingCanvas from './PortraitMattingCanvas.vue'
import { readFileAsDataUrl } from './utils/canvasMatting'

const open = defineModel<boolean>('open', { default: false })

const props = withDefaults(defineProps<{
  characterName?: string
  gameKey?: string
  npcId?: string
  language?: string
  ownerId?: string
  initialPrompt?: string
  initialStyle?: string
  standingPortrait?: StandingPortraitRef | null
  standingPortraitExpressions?: StandingPortraitExpressions | null
  voiceProfile?: string
  live2dModelUrl?: string
  live2dControls?: Live2dControlPolicy | null
}>(), {
  characterName: '',
  gameKey: '',
  npcId: '',
  language: '',
  ownerId: '',
  initialPrompt: '',
  initialStyle: '',
  standingPortrait: null,
  standingPortraitExpressions: null,
  voiceProfile: '',
  live2dModelUrl: '',
  live2dControls: null,
})

const emit = defineEmits<{
  saved: [payload: StandingPortraitDraftPayload]
  saveDraft: [payload: StandingPortraitDraftPayload]
  close: []
}>()

const { t } = useAppLocale()

const activeTab = ref('main')
const draftPortrait = ref<StandingPortraitRef | null>(null)
const draftExpressions = ref<StandingPortraitExpressions>({})
const draftVoiceProfile = ref('')
const draftLive2dUrl = ref('')
const disabledExpressionsText = ref('')
const disabledMotionsText = ref('')
const promptText = ref('')
const styleText = ref('')
const removeBgEnabled = ref(true)
const selectedFile = ref<File | null>(null)
const pendingMattingDataUrl = ref('')
const pendingFileName = ref('portrait.png')
const mainPreviewUrl = ref('')
const busy = ref(false)
const generating = ref(false)
const statusMessage = ref('')
const errorMessage = ref('')

let previewSeq = 0
let isUnmounted = false

const isBindMode = computed(() => Boolean(props.gameKey.trim() && props.npcId.trim()))
const modalTitle = computed(() =>
  props.characterName ? t('portraitDrawerTitleWithName', { name: props.characterName }) : t('portraitDrawerTitle'),
)
const tabs = computed<DfTabItem[]>(() => [
  { id: 'main', label: t('portraitTabMain'), icon: ImageIcon },
  { id: 'expressions', label: t('portraitTabExpressions'), icon: Sparkles, count: Object.keys(draftExpressions.value || {}).length },
  { id: 'voice', label: t('portraitTabVoiceLive2d'), icon: Mic2 },
])

function parsePolicyList(text: string): string[] {
  return text.split(/[\n,]+/).map(item => item.trim()).filter(Boolean)
}

function buildPayload(): StandingPortraitDraftPayload {
  const disabledExpressions = parsePolicyList(disabledExpressionsText.value)
  const disabledMotions = parsePolicyList(disabledMotionsText.value)
  return {
    standing_portrait: draftPortrait.value ? { ...draftPortrait.value } : null,
    standing_portrait_expressions: { ...(draftExpressions.value || {}) },
    voice_profile: draftVoiceProfile.value.trim(),
    live2d_model_url: draftLive2dUrl.value.trim(),
    live2d_controls: {
      ...(disabledExpressions.length ? { disabledExpressions } : {}),
      ...(disabledMotions.length ? { disabledMotions } : {}),
    },
  }
}

function resetDraftFromProps() {
  draftPortrait.value = props.standingPortrait ? { ...props.standingPortrait } : null
  draftExpressions.value = props.standingPortraitExpressions ? { ...props.standingPortraitExpressions } : {}
  draftVoiceProfile.value = props.voiceProfile || ''
  draftLive2dUrl.value = props.live2dModelUrl || ''
  disabledExpressionsText.value = (props.live2dControls?.disabledExpressions || []).join('\n')
  disabledMotionsText.value = (props.live2dControls?.disabledMotions || []).join('\n')
  promptText.value = props.initialPrompt || ''
  styleText.value = props.initialStyle || ''
  selectedFile.value = null
  pendingMattingDataUrl.value = ''
  pendingFileName.value = 'portrait.png'
  statusMessage.value = ''
  errorMessage.value = ''
  activeTab.value = 'main'
}

async function refreshMainPreview() {
  const seq = ++previewSeq
  const refItem = draftPortrait.value
  if (!refItem?.asset_id) {
    mainPreviewUrl.value = ''
    return
  }
  try {
    const url = await resolveStandingPortraitUrl(refItem)
    if (!isUnmounted && seq === previewSeq) mainPreviewUrl.value = url
  } catch {
    if (!isUnmounted && seq === previewSeq) mainPreviewUrl.value = ''
  }
}

watch(open, (next) => {
  if (next) {
    resetDraftFromProps()
    void refreshMainPreview()
  } else {
    pendingMattingDataUrl.value = ''
    selectedFile.value = null
  }
}, { immediate: true })

watch(() => draftPortrait.value?.asset_id || '', () => {
  void refreshMainPreview()
})

async function handleFileChange(file: File | null) {
  selectedFile.value = file
  if (!file) {
    pendingMattingDataUrl.value = ''
    return
  }
  if (!['image/png', 'image/webp'].includes(file.type)) {
    errorMessage.value = t('portraitUnsupportedFormat')
    selectedFile.value = null
    return
  }
  if (file.size > MAX_STANDING_PORTRAIT_BYTES) {
    errorMessage.value = t('portraitFileTooLarge')
    selectedFile.value = null
    return
  }
  errorMessage.value = ''
  statusMessage.value = ''
  try {
    pendingFileName.value = file.name || 'portrait.png'
    pendingMattingDataUrl.value = await readFileAsDataUrl(file)
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : t('portraitUploadFailed')
  }
}

async function persistUploadBase64(base64: string, fileName: string) {
  busy.value = true
  errorMessage.value = ''
  statusMessage.value = ''
  try {
    const result = await standingPortraitsApi.upload(base64, fileName)
    if (!result.ok || !result.standing_portrait) {
      errorMessage.value = result.error || t('portraitUploadFailed')
      return
    }
    draftPortrait.value = result.standing_portrait
    pendingMattingDataUrl.value = ''
    selectedFile.value = null
    statusMessage.value = t('portraitUploadedHint')
    if (isBindMode.value) {
      await standingPortraitsApi.bindNpcStandingPortrait(props.gameKey, props.npcId, { standing_portrait: result.standing_portrait })
    }
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : t('portraitUploadFailed')
  } finally {
    if (!isUnmounted) busy.value = false
  }
}

async function handleGenerate(previewOnly: boolean) {
  const prompt = promptText.value.trim()
  if (!prompt) {
    errorMessage.value = t('portraitPromptRequired')
    return
  }
  generating.value = true
  errorMessage.value = ''
  statusMessage.value = ''
  try {
    const result = await standingPortraitsApi.generate({
      prompt,
      owner_id: props.ownerId || undefined,
      style: styleText.value.trim() || undefined,
      remove_bg: previewOnly ? false : removeBgEnabled.value,
      preview_only: previewOnly,
    })
    if (!result.ok) {
      errorMessage.value = result.error || t('portraitGenerateFailed')
      return
    }
    if (previewOnly && result.preview_data_url) {
      pendingFileName.value = 'generated-portrait.png'
      pendingMattingDataUrl.value = result.preview_data_url
      return
    }
    if (result.standing_portrait) {
      draftPortrait.value = result.standing_portrait
      statusMessage.value = t('portraitGeneratedHint')
      if (isBindMode.value) {
        await standingPortraitsApi.bindNpcStandingPortrait(props.gameKey, props.npcId, { standing_portrait: result.standing_portrait })
      }
    }
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : t('portraitGenerateFailed')
  } finally {
    if (!isUnmounted) generating.value = false
  }
}

async function handleRemoveMain() {
  if (!draftPortrait.value) return
  draftPortrait.value = null
  pendingMattingDataUrl.value = ''
  selectedFile.value = null
  statusMessage.value = t('portraitRemovedHint')
  if (!isBindMode.value) return
  busy.value = true
  errorMessage.value = ''
  try {
    await standingPortraitsApi.bindNpcStandingPortrait(props.gameKey, props.npcId, { standing_portrait: null })
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : t('portraitRemoveFailed')
  } finally {
    if (!isUnmounted) busy.value = false
  }
}

async function syncExpressionsIfBound(_emotion?: CanonicalEmotion) {
  if (!isBindMode.value) return
  try {
    await standingPortraitsApi.bindNpcStandingPortrait(props.gameKey, props.npcId, {
      standing_portrait_expressions: Object.keys(draftExpressions.value || {}).length ? draftExpressions.value : null,
    })
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : t('portraitSaveFailed')
  }
}

async function handleSave() {
  const payload = buildPayload()
  errorMessage.value = ''
  if (!isBindMode.value) {
    emit('saveDraft', payload)
    open.value = false
    emit('close')
    return
  }
  busy.value = true
  try {
    await standingPortraitsApi.bindNpcStandingPortrait(props.gameKey, props.npcId, {
      standing_portrait: payload.standing_portrait,
      standing_portrait_expressions: Object.keys(payload.standing_portrait_expressions).length
        ? payload.standing_portrait_expressions
        : null,
    })
    await gamesApi.updateNpcVoice(props.gameKey, props.npcId, payload.voice_profile || null)
    emit('saved', payload)
    open.value = false
    emit('close')
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : t('portraitSaveFailed')
  } finally {
    if (!isUnmounted) busy.value = false
  }
}

function handleClose() {
  pendingMattingDataUrl.value = ''
  open.value = false
  emit('close')
}

onBeforeUnmount(() => {
  isUnmounted = true
  previewSeq += 1
  pendingMattingDataUrl.value = ''
})
</script>

<template>
  <DfModal
    :open="open"
    :title="modalTitle"
    :subtitle="isBindMode ? t('portraitDrawerSubtitleBind') : t('portraitDrawerSubtitleDraft')"
    width="max-w-3xl"
    @update:open="(val) => { if (!val) handleClose(); else open = true }"
  >
    <div class="space-y-4">
      <DfTabs v-model="activeTab" :items="tabs" />
      <DfAlert v-if="errorMessage" variant="danger">{{ errorMessage }}</DfAlert>
      <DfAlert v-else-if="statusMessage" variant="success">{{ statusMessage }}</DfAlert>

      <div v-if="activeTab === 'main'" class="space-y-4">
        <PortraitMattingCanvas
          v-if="pendingMattingDataUrl"
          :source-data-url="pendingMattingDataUrl"
          :busy="busy"
          @cancel="pendingMattingDataUrl = ''; selectedFile = null"
          @keep-original="(p) => persistUploadBase64(p.base64, pendingFileName)"
          @apply="(p) => persistUploadBase64(p.base64, pendingFileName)"
        />
        <div v-else class="grid grid-cols-1 md:grid-cols-[220px_1fr] gap-4">
          <div class="space-y-2">
            <div class="portrait-stage-preview relative h-64 w-full overflow-hidden rounded-xl border border-[var(--border-default)] flex items-center justify-center">
              <img v-if="mainPreviewUrl" :src="mainPreviewUrl" :alt="characterName || t('portraitTabMain')" class="max-h-full max-w-full object-contain select-none" />
              <div v-else class="flex flex-col items-center gap-1.5 text-xs text-[var(--text-muted)] px-3 text-center">
                <ImageIcon class="h-6 w-6 opacity-60" aria-hidden="true" />
                <span>{{ t('portraitNoImageYet') }}</span>
              </div>
              <DfBadge v-if="draftPortrait?.asset_id" variant="success" size="sm" class="absolute left-2 top-2">
                {{ t('portraitStatusReady') }}
              </DfBadge>
            </div>
            <DfButton
              v-if="draftPortrait?.asset_id"
              size="xs"
              variant="danger"
              class="w-full"
              :disabled="busy || generating"
              data-testid="remove-main-portrait-btn"
              @click="handleRemoveMain"
            >
              <Trash2 class="h-3.5 w-3.5" aria-hidden="true" />
              <span>{{ t('portraitRemoveMainBtn') }}</span>
            </DfButton>
          </div>

          <div class="space-y-4">
            <DfField :label="t('portraitUploadSectionLabel')" :hint="t('portraitUploadFormatHint')">
              <DfFilePicker
                :accept="STANDING_PORTRAIT_ACCEPT"
                :file="selectedFile"
                :disabled="busy || generating"
                :button-label="t('portraitUploadBtn')"
                :placeholder="t('portraitUploadHint')"
                @change="handleFileChange"
              />
            </DfField>

            <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-3">
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-semibold text-[var(--text-primary)]">{{ t('portraitAiGenerateTitle') }}</span>
                <label class="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)] cursor-pointer select-none">
                  <span>{{ t('portraitRemoveBgSwitch') }}</span>
                  <DfSwitch v-model="removeBgEnabled" :label="t('portraitRemoveBgSwitch')" />
                </label>
              </div>
              <DfField :label="t('portraitPromptLabel')">
                <DfTextarea v-model="promptText" :rows="3" :placeholder="t('portraitPromptPlaceholder')" :disabled="busy || generating" />
              </DfField>
              <DfField :label="t('portraitStyleLabel')">
                <DfInput v-model="styleText" :placeholder="t('portraitStylePlaceholder')" :disabled="busy || generating" />
              </DfField>
              <div class="flex flex-wrap items-center justify-end gap-2">
                <DfButton size="sm" variant="outline" :loading="generating" :disabled="busy || !promptText.trim()" data-testid="generate-preview-portrait-btn" @click="handleGenerate(true)">
                  <Sparkles class="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{{ t('portraitGeneratePreviewBtn') }}</span>
                </DfButton>
                <DfButton size="sm" variant="accent-soft" :loading="generating" :disabled="busy || !promptText.trim()" data-testid="generate-save-portrait-btn" @click="handleGenerate(false)">
                  <Sparkles class="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{{ t('portraitGenerateSaveBtn') }}</span>
                </DfButton>
              </div>
            </div>
          </div>
        </div>
      </div>

      <ExpressionGrid
        v-else-if="activeTab === 'expressions'"
        v-model:expressions="draftExpressions"
        :main-portrait="draftPortrait"
        :character-prompt="promptText"
        :style="styleText"
        :owner-id="ownerId"
        :disabled="busy || generating"
        @asset-uploaded="(emotion) => syncExpressionsIfBound(emotion)"
        @asset-generated="(emotion) => syncExpressionsIfBound(emotion)"
        @cleared="(emotion) => syncExpressionsIfBound(emotion)"
        @error="(msg) => { errorMessage = msg }"
      />

      <div v-else-if="activeTab === 'voice'" class="space-y-4">
        <VoicePicker v-model="draftVoiceProfile" :language="language" :disabled="busy" compact />
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-3">
          <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('portraitLive2dTitle') }}</div>
          <DfField :label="t('portraitLive2dUrlLabel')" :hint="t('portraitLive2dUrlHint')">
            <DfInput v-model="draftLive2dUrl" :placeholder="t('portraitLive2dUrlPlaceholder')" :disabled="busy" />
          </DfField>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <DfField :label="t('portraitLive2dDisabledExpressions')" :hint="t('portraitLive2dListHint')">
              <DfTextarea v-model="disabledExpressionsText" :rows="2" :disabled="busy" />
            </DfField>
            <DfField :label="t('portraitLive2dDisabledMotions')" :hint="t('portraitLive2dListHint')">
              <DfTextarea v-model="disabledMotionsText" :rows="2" :disabled="busy" />
            </DfField>
          </div>
        </div>
      </div>
    </div>

    <template #footer>
      <DfButton size="sm" variant="outline" :disabled="busy || generating" @click="handleClose">{{ t('cancel') }}</DfButton>
      <DfButton size="sm" variant="primary" :loading="busy" :disabled="generating || Boolean(pendingMattingDataUrl)" data-testid="save-standing-portrait-btn" @click="handleSave">
        {{ isBindMode ? t('save') : t('portraitSaveDraftBtn') }}
      </DfButton>
    </template>
  </DfModal>
</template>

<style scoped>
.portrait-stage-preview {
  background-color: var(--bg-surface-2);
  background-image:
    linear-gradient(45deg, var(--bg-surface-3) 25%, transparent 25%),
    linear-gradient(-45deg, var(--bg-surface-3) 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, var(--bg-surface-3) 75%),
    linear-gradient(-45deg, transparent 75%, var(--bg-surface-3) 75%);
  background-size: 16px 16px;
  background-position: 0 0, 0 8px, 8px -8px, -8px 0;
}
</style>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Plus } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import { catalogApi } from '@/api/modules/catalog'
import { useAppLocale } from '@/lib/i18n'
import { CANONICAL_ID_RE, createBlankSceneDocument, makePlaceableId } from './tacticalDocument'

const props = defineProps<{
  open: boolean
  gameKey: string
}>()

const emit = defineEmits<{
  close: []
  created: [sceneId: string]
}>()

const { t } = useAppLocale()

const displayName = ref('')
const canonicalId = ref('')
const creating = ref(false)
const error = ref('')

const idValid = computed(() => CANONICAL_ID_RE.test(canonicalId.value.trim()))

async function submit() {
  if (!props.gameKey || !idValid.value || creating.value) return
  creating.value = true
  error.value = ''
  try {
    const list = await catalogApi.tacticalScenes(props.gameKey)
    const id = canonicalId.value.trim()
    const doc = createBlankSceneDocument(id, displayName.value.trim() || id)
    const res = await catalogApi.createTacticalScene(props.gameKey, doc, list.revision)
    const createdId = String((res as Record<string, unknown>).scene_id || res.scene?.canonical_id || id)
    emit('created', createdId)
    emit('close')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    creating.value = false
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return
    displayName.value = ''
    canonicalId.value = makePlaceableId('scene')
    error.value = ''
  },
)
</script>

<template>
  <DfModal :open="open" :title="t('tacticalCreateSceneTitle')" width="max-w-md" @close="emit('close')">
    <div class="space-y-3.5 text-xs">
      <p class="text-[var(--text-muted)]">{{ t('tacticalCreateSceneHint') }}</p>
      <div class="space-y-1">
        <label class="font-semibold text-[var(--text-secondary)]">{{ t('name') }}</label>
        <DfInput v-model="displayName" :placeholder="t('tacticalCreateSceneNamePlaceholder')" />
      </div>
      <div class="space-y-1">
        <label class="font-semibold text-[var(--text-secondary)]">{{ t('tacticalCanonicalId') }}</label>
        <DfInput v-model="canonicalId" class="font-mono" />
        <p v-if="!idValid" class="text-[11px] text-[var(--danger)]">{{ t('tacticalCanonicalIdInvalid') }}</p>
      </div>
      <p v-if="error" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-[var(--danger)]">{{ error }}</p>
    </div>

    <template #footer>
      <DfButton variant="ghost" :disabled="creating" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="creating" :disabled="!idValid" @click="submit">
        <Plus class="h-3.5 w-3.5" />
        <span>{{ t('create') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>

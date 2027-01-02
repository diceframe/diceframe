<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Plus } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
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
const terrainTheme = ref('interior')
const styleGenre = ref('auto')
const creating = ref(false)
const error = ref('')

const terrainOptions = computed(() => [
  { value: 'none', label: t('tacticalStyleThemeBlank') },
  { value: 'interior', label: t('tacticalProceduralThemeInterior') },
  { value: 'cave', label: t('tacticalProceduralThemeCave') },
  { value: 'forest', label: t('tacticalProceduralThemeForest') },
  { value: 'swamp', label: t('tacticalProceduralThemeSwamp') },
  { value: 'riverside', label: t('tacticalProceduralThemeRiverside') },
  { value: 'field', label: t('tacticalProceduralThemeField') },
])

const genreOptions = computed(() => [
  { value: 'auto', label: t('tacticalStyleGenreAuto') },
  { value: 'fantasy', label: t('tacticalStyleGenreFantasy') },
  { value: 'noir', label: t('tacticalStyleGenreNoir') },
  { value: 'wuxia', label: t('tacticalStyleGenreWuxia') },
  { value: 'cyberpunk', label: t('tacticalStyleGenreCyberpunk') },
])

const idValid = computed(() => CANONICAL_ID_RE.test(canonicalId.value.trim()))

async function submit() {
  if (!props.gameKey || !idValid.value || creating.value) return
  creating.value = true
  error.value = ''
  try {
    const list = await catalogApi.tacticalScenes(props.gameKey)
    const id = canonicalId.value.trim()
    const doc = createBlankSceneDocument(id, displayName.value.trim() || id)
    if (terrainTheme.value !== 'none') {
      const meta: Record<string, unknown> = {
        version: 1,
        theme: terrainTheme.value,
        seed: ((Date.now() ^ Math.floor(Math.random() * 0x7fffffff)) >>> 0) || 1,
        width: 16,
        height: 12,
        night: false,
      }
      if (styleGenre.value !== 'auto') meta.genre = styleGenre.value
      doc.flags = { diceframe: { procedural_battlemap: meta } }
    }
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
    terrainTheme.value = 'interior'
    styleGenre.value = 'auto'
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
      <div class="grid grid-cols-2 gap-2.5">
        <div class="space-y-1">
          <label class="font-semibold text-[var(--text-secondary)]">{{ t('tacticalStyleThemeLabel') }}</label>
          <DfSelect v-model="terrainTheme" :options="terrainOptions" size="sm" />
        </div>
        <div v-if="terrainTheme !== 'none'" class="space-y-1">
          <label class="font-semibold text-[var(--text-secondary)]">{{ t('tacticalStyleGenreLabel') }}</label>
          <DfSelect v-model="styleGenre" :options="genreOptions" size="sm" />
        </div>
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

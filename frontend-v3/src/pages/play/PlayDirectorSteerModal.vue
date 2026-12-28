<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, Compass } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  gameKey: string
  isGm?: boolean
  open: boolean
}>(), { isGm: false })

const emit = defineEmits<{
  close: []
  refresh: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

// 3. Director Steer (Localized presets)
const directorPreset = ref('')
const directorText = ref('')
const directorArmed = ref(false)
const directorBusy = ref(false)
const DIRECTOR_PRESETS = computed(() => [
  { id: 'combat', label: t('chronicleDirectorPresetCombat') },
  { id: 'clue', label: t('chronicleDirectorPresetClue') },
  { id: 'social', label: t('chronicleDirectorPresetSocial') },
  { id: 'respite', label: t('chronicleDirectorPresetRespite') },
  { id: 'twist', label: t('chronicleDirectorPresetTwist') },
  { id: 'windfall', label: t('chronicleDirectorPresetWindfall') },
])
const canSubmit = computed(() => Boolean(directorPreset.value || directorText.value.trim()))

async function loadDirector() {
  if (!props.gameKey) return
  try {
    const res = await gamesApi.directorGet(props.gameKey)
    directorArmed.value = Boolean(res.armed)
    directorPreset.value = res.preset || ''
    directorText.value = res.text || ''
  } catch { /* ignore */ }
}

async function armDirector() {
  if (!props.gameKey || !canSubmit.value) return
  directorBusy.value = true
  try {
    await gamesApi.directorSet(props.gameKey, { preset: directorPreset.value, text: directorText.value.trim() })
    directorArmed.value = true
    toast.success(t('directorSteerActive'))
    emit('close')
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    directorBusy.value = false
  }
}

async function clearDirector() {
  if (!props.gameKey) return
  directorBusy.value = true
  try {
    await gamesApi.directorClear(props.gameKey)
    directorArmed.value = false
    directorPreset.value = ''
    directorText.value = ''
    toast.success(t('directorClear'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    directorBusy.value = false
  }
}

watch(() => props.open, (v) => { if (v) void loadDirector() })
</script>

<template>
  <!-- Director Steer Modal (GM Only) -->
  <DfModal :open="open && isGm" :title="t('directorSteer')" width="max-w-lg" @close="emit('close')">
    <div class="space-y-4">
      <div v-if="directorArmed" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs text-[var(--accent-strong)]">
        <span class="inline-flex items-center gap-1.5 font-semibold"><Compass class="h-4 w-4" />{{ t('directorSteerActive') }}</span>
        <button type="button" class="underline cursor-pointer" @click="clearDirector">{{ t('directorClear') }}</button>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="p in DIRECTOR_PRESETS"
          :key="p.id"
          type="button"
          class="h-8 px-3 rounded-lg border text-xs font-medium cursor-pointer"
          :class="directorPreset === p.id
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="directorPreset = directorPreset === p.id ? '' : p.id"
        >
          {{ p.label }}
        </button>
      </div>
      <textarea
        v-model="directorText"
        rows="4"
        :placeholder="t('directorSteerPlaceholder')"
        class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-[13.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
      />
    </div>
    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="directorBusy" :disabled="!canSubmit" @click="armDirector">
        <Check class="h-3.5 w-3.5" />
        <span>{{ t('confirm') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>

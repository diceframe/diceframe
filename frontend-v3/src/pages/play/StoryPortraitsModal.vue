<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Search, Users } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import PortraitPickerModal from '@/pages/characters/PortraitPickerModal.vue'
import { playDeepApi } from '@/features/rulesets/api'
import { errorMessage } from '@/api/client'
import type { CharacterPortrait } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

interface SpeakerRecord {
  id: string
  name: string
  portrait?: CharacterPortrait | null
  first_round?: number
}

const props = defineProps<{
  open: boolean
  gameKey: string
  ruleId?: string
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  refresh: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const speakers = ref<SpeakerRecord[]>([])
const search = ref('')
const loading = ref(false)
const savingId = ref('')
const pickerSpeaker = ref<SpeakerRecord | null>(null)
const mergeTargets = ref<Record<string, string>>({})

const filteredSpeakers = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return speakers.value
  return speakers.value.filter(s => `${s.name} ${s.id}`.toLowerCase().includes(q))
})

function duplicatesOf(item: SpeakerRecord): SpeakerRecord[] {
  if (!item.id.startsWith('g_')) return []
  return speakers.value.filter(other => other.id !== item.id && other.name === item.name)
}

async function loadSpeakers() {
  if (!props.gameKey) return
  loading.value = true
  try {
    const res = await playDeepApi.storySpeakers(props.gameKey)
    const raw = res.speakers || res.items
    speakers.value = Array.isArray(raw) ? (raw as SpeakerRecord[]) : []
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

async function savePortrait(speaker: SpeakerRecord, portrait: CharacterPortrait | null) {
  savingId.value = speaker.id
  try {
    await playDeepApi.updateSpeakerPortrait(props.gameKey, speaker.id, { portrait })
    toast.success(t('settingsSaved'))
    await loadSpeakers()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    savingId.value = ''
  }
}

async function mergeSpeaker(item: SpeakerRecord) {
  const targetId = mergeTargets.value[item.id]
  if (!targetId || savingId.value) return
  savingId.value = item.id
  try {
    await playDeepApi.mergeStorySpeakers(props.gameKey, { source_id: item.id, target_id: targetId })
    toast.success(t('settingsSaved'))
    mergeTargets.value = {}
    await loadSpeakers()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    savingId.value = ''
  }
}

watch(() => props.open, (isOpen) => {
  if (isOpen) void loadSpeakers()
})
</script>

<template>
  <DfModal :open="open" :title="t('storyPortraits')" width="max-w-xl" @close="emit('update:open', false)">
    <div class="space-y-3 text-xs">
      <div class="relative">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
        <DfInput v-model="search" :placeholder="t('storyPortraitSearch')" class="pl-8" />
      </div>

      <p v-if="loading" class="py-6 text-center text-[var(--text-muted)]">{{ t('storyPortraitsLoading') }}</p>
      <p v-else-if="!filteredSpeakers.length" class="py-6 text-center text-[var(--text-muted)]">{{ t('storyPortraitsEmpty') }}</p>

      <div v-else class="space-y-2 max-h-[56vh] overflow-y-auto pr-1">
        <article
          v-for="item in filteredSpeakers"
          :key="item.id"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2"
        >
          <div class="flex items-center gap-3">
            <PortraitImage :portrait="item.portrait" :rule-id="ruleId" :seed="item.id" :name="item.name" :size="42" fallback-mode="silhouette" />
            <div class="min-w-0 flex-1">
              <strong class="block text-[var(--text-primary)] truncate">{{ item.name }}</strong>
              <span class="font-mono text-[10.5px] text-[var(--text-muted)]">
                {{ item.id.slice(-6) }}<template v-if="item.first_round !== undefined"> · R{{ item.first_round }}</template>
              </span>
            </div>
            <DfButton size="xs" variant="outline" :loading="savingId === item.id" @click="pickerSpeaker = item">
              {{ t('storyPortraitChange') }}
            </DfButton>
          </div>

          <div v-if="duplicatesOf(item).length" class="pt-2 border-t border-[var(--border-subtle)]/70 flex flex-wrap items-center gap-2">
            <Users class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
            <select
              v-model="mergeTargets[item.id]"
              class="h-7 flex-1 min-w-[140px] rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)]"
            >
              <option value="">{{ t('speakersMergeTitle') }}</option>
              <option v-for="dup in duplicatesOf(item)" :key="dup.id" :value="dup.id">
                {{ dup.name }} ({{ dup.id.slice(-6) }})
              </option>
            </select>
            <DfButton size="xs" variant="primary" :disabled="!mergeTargets[item.id] || Boolean(savingId)" @click="mergeSpeaker(item)">
              {{ t('confirm') }}
            </DfButton>
          </div>
        </article>
      </div>
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('update:open', false)">{{ t('close') }}</DfButton>
    </template>
  </DfModal>

  <PortraitPickerModal
    :open="Boolean(pickerSpeaker)"
    :character-name="pickerSpeaker?.name || ''"
    @close="pickerSpeaker = null"
    @select="(p) => { if (pickerSpeaker) { const s = pickerSpeaker; pickerSpeaker = null; void savePortrait(s, p) } }"
  />
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { Play, Plus, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  ttsRate: number
  onBeforeTest: () => Promise<boolean>
}>()

const { locale, t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()

const voiceProfiles = ref<Array<Record<string, unknown>>>([])
const newProfileName = ref('')
const newProfileVoice = ref('')
const profileBusy = ref(false)
const auditioningId = ref('')
const activeUrls = new Set<string>()

function revokeAll() {
  for (const url of activeUrls) URL.revokeObjectURL(url)
  activeUrls.clear()
}

async function loadProfiles() {
  try {
    const res = await configApi.ttsProfiles()
    voiceProfiles.value = Array.isArray(res.profiles) ? res.profiles : []
  } catch {
    voiceProfiles.value = []
  }
}

async function addProfile() {
  if (!newProfileName.value.trim()) return
  profileBusy.value = true
  try {
    const voiceVal = newProfileVoice.value.trim() || String(store.config.tts_default_voice || '')
    await configApi.createTtsProfile({
      name: newProfileName.value.trim(),
      label: newProfileName.value.trim(),
      voice: voiceVal,
      voice_id: voiceVal,
    })
    newProfileName.value = ''
    newProfileVoice.value = ''
    await loadProfiles()
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    profileBusy.value = false
  }
}

async function removeProfile(id: string) {
  if (!id) return
  profileBusy.value = true
  try {
    await configApi.deleteTtsProfile(id)
    await loadProfiles()
    toast.success(t('deleted'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    profileBusy.value = false
  }
}

async function auditionProfile(prof: Record<string, unknown>) {
  const voiceKey = String(prof.id || prof.voice_id || prof.voice || '')
  if (!voiceKey) return
  auditioningId.value = voiceKey
  let url = ''
  try {
    if (!(await props.onBeforeTest())) return
    const res = await configApi.ttsTest({
      text: t('ttsTestText'),
      voice: voiceKey,
      language: locale.value,
      speed: props.ttsRate,
    })
    const blob = await res.blob()
    url = URL.createObjectURL(blob)
    activeUrls.add(url)
    const audio = new Audio(url)
    audio.playbackRate = props.ttsRate
    const cleanup = () => {
      if (url) {
        URL.revokeObjectURL(url)
        activeUrls.delete(url)
        url = ''
      }
    }
    audio.onended = cleanup
    audio.onerror = cleanup
    await audio.play()
  } catch (err) {
    if (url) {
      URL.revokeObjectURL(url)
      activeUrls.delete(url)
    }
    toast.error(errorMessage(err))
  } finally {
    auditioningId.value = ''
  }
}

onMounted(() => { void loadProfiles() })
onBeforeUnmount(revokeAll)
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
    <header class="px-4 py-3 flex items-center justify-between gap-2">
      <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('ttsProfilesTitle') }}</h3>
      <span class="text-xs font-mono text-[var(--text-muted)]">{{ voiceProfiles.length }}</span>
    </header>
    <div class="p-4 space-y-2.5">
      <div class="grid grid-cols-1 sm:grid-cols-[1fr_1fr_auto] gap-2">
        <DfInput v-model="newProfileName" :placeholder="t('ttsVoiceNamePlaceholder')" />
        <input
          v-model="newProfileVoice"
          list="df-v3-tts-voices"
          :placeholder="t('ttsVoiceIdPlaceholder')"
          class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        />
        <DfButton size="sm" variant="primary" :loading="profileBusy" :disabled="!newProfileName.trim()" @click="addProfile">
          <Plus class="h-3.5 w-3.5" />
          <span>{{ t('ttsAddProfile') }}</span>
        </DfButton>
      </div>
      <p v-if="!voiceProfiles.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
      <div v-else class="space-y-1.5">
        <div
          v-for="(prof, idx) in voiceProfiles"
          :key="String(prof.id || idx)"
          class="flex items-center justify-between gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 text-xs"
        >
          <div class="min-w-0">
            <strong class="block text-[var(--text-primary)] truncate">{{ prof.name || prof.label || prof.id }}</strong>
            <small class="font-mono text-[11px] text-[var(--text-muted)] truncate">{{ prof.voice || prof.voice_id || prof.provider || '' }}</small>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <DfButton
              size="xs"
              variant="outline"
              :loading="auditioningId === String(prof.id || prof.voice_id || prof.voice || '')"
              @click="auditionProfile(prof)"
            >
              <Play class="h-3 w-3" />
              <span>{{ t('previewVoice') }}</span>
            </DfButton>
            <DfButton v-if="prof.id" size="xs" variant="danger" :loading="profileBusy" @click="removeProfile(String(prof.id))">
              <Trash2 class="h-3 w-3" />
            </DfButton>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

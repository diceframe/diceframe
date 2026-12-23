<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import ExperienceAppearanceSection from './ExperienceAppearanceSection.vue'
import ExperienceGameSection from './ExperienceGameSection.vue'
import ExperienceVoiceSection from './ExperienceVoiceSection.vue'
import { configApi } from '@/api/endpoints'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { isGameSectionDirty, isVoiceSectionDirty } from './settingsDirty'
import { normalizeVoiceChoices, type VoiceChoiceOption } from './voiceChoices'

const props = defineProps<{
  section: 'game' | 'general' | 'appearance'
}>()

const store = useSettingsStore()
const gameRef = ref<InstanceType<typeof ExperienceGameSection> | null>(null)
const voiceRef = ref<InstanceType<typeof ExperienceVoiceSection> | null>(null)
const voiceChoices = ref<VoiceChoiceOption[]>([])

function loadVoiceChoices() {
  if (voiceChoices.value.length) return
  configApi.ttsVoices().then((res) => {
    voiceChoices.value = normalizeVoiceChoices(res.voices)
  }).catch(() => {})
}

const isDirty = computed(() => {
  if (!store.loaded) return false
  if (props.section === 'game') return isGameSectionDirty(store.config, store.savedConfig)
  if (props.section === 'general') return isVoiceSectionDirty(store.config, store.savedConfig)
  return false
})

const saving = computed(() => {
  if (props.section === 'game') return Boolean(gameRef.value?.saving)
  if (props.section === 'general') return Boolean(voiceRef.value?.saving)
  return false
})

async function save(): Promise<boolean> {
  if (props.section === 'game') return gameRef.value ? gameRef.value.save() : true
  if (props.section === 'general') return voiceRef.value ? voiceRef.value.save() : true
  return true
}

function discard() {
  store.revertConfig()
}

defineExpose({ isDirty, saving, save, discard })

watch(() => props.section, (next) => {
  if (next === 'general') loadVoiceChoices()
})
onMounted(() => {
  if (props.section === 'general') loadVoiceChoices()
})
</script>

<template>
  <ExperienceGameSection v-if="section === 'game'" ref="gameRef" />
  <ExperienceVoiceSection v-else-if="section === 'general'" ref="voiceRef" :voice-choices="voiceChoices" />
  <ExperienceAppearanceSection v-else />
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import InfraAboutSection from './InfraAboutSection.vue'
import InfraHandoffSection from './InfraHandoffSection.vue'
import InfraNetworkSection from './InfraNetworkSection.vue'
import InfraSecuritySection from './InfraSecuritySection.vue'
import InfraSharingSection from './InfraSharingSection.vue'
import HonorsPane from './HonorsPane.vue'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { isAboutSectionDirty, isSharingSectionDirty } from './settingsDirty'

const props = defineProps<{
  section: 'network' | 'sharing' | 'handoff' | 'security' | 'honors' | 'about'
}>()

const store = useSettingsStore()
const networkRef = ref<InstanceType<typeof InfraNetworkSection> | null>(null)
const sharingRef = ref<InstanceType<typeof InfraSharingSection> | null>(null)
const handoffRef = ref<InstanceType<typeof InfraHandoffSection> | null>(null)
const securityRef = ref<InstanceType<typeof InfraSecuritySection> | null>(null)
const aboutRef = ref<InstanceType<typeof InfraAboutSection> | null>(null)

const isDirty = computed(() => {
  if (!store.loaded) return false
  if (props.section === 'network') return Boolean(networkRef.value?.isDirty)
  if (props.section === 'sharing') return isSharingSectionDirty(store.config, store.savedConfig)
  if (props.section === 'handoff') return Boolean(handoffRef.value?.isDirty)
  if (props.section === 'security') return Boolean(securityRef.value?.isDirty)
  if (props.section === 'about') return isAboutSectionDirty(store.config, store.savedConfig)
  return false
})

const saving = computed(() => {
  if (props.section === 'network') return Boolean(networkRef.value?.saving)
  if (props.section === 'sharing') return Boolean(sharingRef.value?.saving)
  if (props.section === 'handoff') return Boolean(handoffRef.value?.saving)
  if (props.section === 'about') return Boolean(aboutRef.value?.saving)
  return false
})

async function save(): Promise<boolean> {
  if (props.section === 'network') return networkRef.value ? networkRef.value.save() : true
  if (props.section === 'sharing') return sharingRef.value ? sharingRef.value.save() : true
  if (props.section === 'handoff') return handoffRef.value ? handoffRef.value.save() : true
  if (props.section === 'security') return securityRef.value ? securityRef.value.save() : true
  if (props.section === 'about') return aboutRef.value ? aboutRef.value.save() : true
  return true
}

function discard() {
  store.revertConfig()
  networkRef.value?.resetDrafts()
  handoffRef.value?.resetDrafts()
  securityRef.value?.resetDrafts()
}

defineExpose({ isDirty, saving, save, discard })
</script>

<template>
  <InfraNetworkSection v-if="section === 'network'" ref="networkRef" />
  <InfraSharingSection v-else-if="section === 'sharing'" ref="sharingRef" />
  <InfraHandoffSection v-else-if="section === 'handoff'" ref="handoffRef" />
  <InfraSecuritySection v-else-if="section === 'security'" ref="securityRef" />
  <!-- HONORS CABINET & COMMUNITY WALL -->
  <HonorsPane v-else-if="section === 'honors'" />
  <InfraAboutSection v-else ref="aboutRef" />
</template>

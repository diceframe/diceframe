<script setup lang="ts">
import { defineAsyncComponent } from 'vue'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import PlayNpcPortraitBridge from './PlayNpcPortraitBridge.vue'

const SocialPhoneDrawer = defineAsyncComponent(
  () => import('@/features/social-phone/SocialPhoneDrawer.vue'),
)

const phoneOpen = defineModel<boolean>('phoneOpen', { default: false })
const portraitStudioOpen = defineModel<boolean>('portraitStudioOpen', { default: false })
const phoneUnread = defineModel<number>('phoneUnread', { default: 0 })

const props = withDefaults(defineProps<{
  gameKey: string
  actorUid?: string
  players?: PlayerSeat[]
  npcs?: Array<Record<string, unknown>>
  language?: string
  sceneName?: string
  isGm?: boolean
}>(), {
  actorUid: '',
  players: () => [],
  npcs: () => [],
  language: '',
  sceneName: '',
  isGm: true,
})

const emit = defineEmits<{
  'open-stage': []
  'meet-action': [text: string]
  speak: [key: string, text: string]
  refresh: []
}>()

const { t } = useAppLocale()

function handleMeetCharacter(payload: { npcKey: string; npcName: string; location: string; title: string }) {
  const text = t('playMeetActionPrompt', {
    location: payload.location,
    title: payload.title,
    name: payload.npcName,
  })
  emit('meet-action', text)
}

function handlePhoneSpeak(payload: { text: string; speakerName: string; npcKey: string; emotion?: string }) {
  emit('speak', `phone-${payload.npcKey}-${payload.text.slice(0, 12)}`, payload.text)
}
</script>

<template>
  <SocialPhoneDrawer
    v-if="phoneOpen"
    v-model:open="phoneOpen"
    :game-key="props.gameKey"
    :actor-uid="props.actorUid"
    @unread-change="phoneUnread = $event"
    @speak="handlePhoneSpeak"
    @open-stage="emit('open-stage')"
    @meet-character="handleMeetCharacter"
    @refresh-game="emit('refresh')"
  />

  <PlayNpcPortraitBridge
    v-model:open="portraitStudioOpen"
    :game-key="props.gameKey"
    :players="props.players"
    :npcs="props.npcs"
    :language="props.language"
    :scene-name="props.sceneName"
    :is-gm="props.isGm"
    @saved="emit('refresh')"
  />
</template>

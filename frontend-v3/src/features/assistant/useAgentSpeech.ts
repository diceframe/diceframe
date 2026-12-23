import { onBeforeUnmount, ref, type Ref } from 'vue'
import type { AgentUiMessage } from './AgentMessageItem.vue'
import { speakAssistantText } from './api'
import { browserSpeak, stopBrowserSpeak } from '@/lib/voice'

export function useAgentSpeech(locale: Ref<string>) {
  const speakingId = ref('')
  let activeAudio: HTMLAudioElement | null = null
  let activeAudioUrl = ''

  function stopAgentAudio() {
    stopBrowserSpeak()
    if (activeAudio) { activeAudio.pause(); activeAudio = null }
    if (activeAudioUrl) { URL.revokeObjectURL(activeAudioUrl); activeAudioUrl = '' }
    speakingId.value = ''
  }

  async function toggleSpeakMsg(msg: AgentUiMessage) {
    if (speakingId.value === msg.id) { stopAgentAudio(); return }
    stopAgentAudio()
    speakingId.value = msg.id
    try {
      const blob = await speakAssistantText(msg.content.slice(0, 1800), locale.value)
      activeAudioUrl = URL.createObjectURL(blob)
      activeAudio = new Audio(activeAudioUrl)
      activeAudio.onended = stopAgentAudio
      activeAudio.onerror = stopAgentAudio
      await activeAudio.play()
    } catch {
      browserSpeak(msg.content.slice(0, 1200), () => { speakingId.value = '' })
    }
  }

  onBeforeUnmount(stopAgentAudio)

  return {
    speakingId,
    stopAgentAudio,
    toggleSpeakMsg,
  }
}

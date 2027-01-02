<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Calendar, MessageCircle, RefreshCw, Smartphone, Sparkles } from 'lucide-vue-next'
import { errorMessage } from '@/api/client'
import {
  socialPhoneApi,
  type PhoneMomentPost,
  type SocialPhoneView,
} from '@/api/modules/socialPhone'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfTabs, { type DfTabItem } from '@/components/ui/DfTabs.vue'
import PhoneDmTab from './PhoneDmTab.vue'
import PhoneMomentsTab from './PhoneMomentsTab.vue'
import PhoneScheduleTab from './PhoneScheduleTab.vue'
import { useAppLocale } from '@/lib/i18n'

export type SocialPhoneTabId = 'dm' | 'moments' | 'schedule'

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  actorUid?: string
  initialTab?: SocialPhoneTabId
  initialNpcKey?: string
}>(), {
  actorUid: '',
  initialTab: 'dm',
  initialNpcKey: '',
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  close: []
  'unread-change': [count: number]
  speak: [payload: { text: string; speakerName: string; npcKey: string; emotion?: string }]
  'open-stage': [npcKey: string]
  'meet-character': [payload: { npcKey: string; npcName: string; location: string; title: string }]
  'refresh-game': []
}>()

const { t } = useAppLocale()

const activeTab = ref<string>(props.initialTab)
const selectedNpcKey = ref<string>(props.initialNpcKey)
const composeOpen = ref(false)

const phoneView = ref<SocialPhoneView | null>(null)
const loading = ref(false)
const loaded = ref(false)
const loadError = ref('')
const actionError = ref('')

const sendingDm = ref(false)
const creatingMoment = ref(false)
const generatingMoment = ref(false)
const generatingSchedule = ref(false)
const photoBusyIds = reactive<Record<string, boolean>>({})
const likeBusyIds = reactive<Record<string, boolean>>({})
const commentBusyIds = reactive<Record<string, boolean>>({})

let loadVersion = 0

const contacts = computed(() => phoneView.value?.contacts || [])
const threads = computed(() => phoneView.value?.threads || {})
const moments = computed(() => phoneView.value?.moments || [])
const schedule = computed(() => phoneView.value?.schedule || {})

const tabItems = computed<DfTabItem[]>(() => [
  {
    id: 'dm',
    label: String(t('socialPhone.tabMessages')),
    icon: MessageCircle,
    count: contacts.value.length || undefined,
  },
  {
    id: 'moments',
    label: String(t('socialPhone.tabMoments')),
    icon: Sparkles,
    count: moments.value.length || undefined,
  },
  {
    id: 'schedule',
    label: String(t('socialPhone.tabSchedule')),
    icon: Calendar,
  },
])

function syncSelectedNpc() {
  const list = contacts.value
  if (!list.length) {
    selectedNpcKey.value = ''
    return
  }
  if (props.initialNpcKey && list.some(c => c.npc_key === props.initialNpcKey)) {
    if (!selectedNpcKey.value || !list.some(c => c.npc_key === selectedNpcKey.value)) {
      selectedNpcKey.value = props.initialNpcKey
      return
    }
  }
  if (!selectedNpcKey.value || !list.some(c => c.npc_key === selectedNpcKey.value)) {
    selectedNpcKey.value = list[0]!.npc_key
  }
}

function replaceMoment(updated: PhoneMomentPost) {
  if (!phoneView.value) return
  const idx = phoneView.value.moments.findIndex(m => m.id === updated.id)
  if (idx >= 0) {
    phoneView.value.moments.splice(idx, 1, updated)
  } else {
    phoneView.value.moments.unshift(updated)
  }
}

async function loadView() {
  if (!props.gameKey) return
  const version = ++loadVersion
  loading.value = true
  loadError.value = ''
  actionError.value = ''
  try {
    const view = await socialPhoneApi.getView(props.gameKey)
    if (version !== loadVersion) return
    phoneView.value = view
    loaded.value = true
    syncSelectedNpc()
    emit('unread-change', view.unread_count)

    try {
      const readRes = await socialPhoneApi.markRead(props.gameKey)
      if (version !== loadVersion) return
      if (phoneView.value) phoneView.value.unread_count = readRes.unread_count
      emit('unread-change', readRes.unread_count)
    } catch {
      // Non-fatal: keep loaded view visible even if markRead fails.
    }
  } catch (err) {
    if (version !== loadVersion) return
    loadError.value = errorMessage(err)
  } finally {
    if (version === loadVersion) loading.value = false
  }
}

watch(
  () => [props.open, props.gameKey],
  ([isOpen, gameKey]) => {
    if (isOpen && gameKey) {
      activeTab.value = props.initialTab
      if (props.initialNpcKey) selectedNpcKey.value = props.initialNpcKey
      void loadView()
    }
  },
  { immediate: true },
)

watch(() => props.initialTab, (tab) => {
  if (props.open && tab) activeTab.value = tab
})

function onOpenChange(next: boolean) {
  emit('update:open', next)
  if (!next) {
    composeOpen.value = false
    emit('close')
  }
}

function closeDrawer() {
  onOpenChange(false)
}

async function onSendDm(payload: { npcKey: string; text: string }) {
  if (!props.gameKey || sendingDm.value) return
  sendingDm.value = true
  actionError.value = ''
  try {
    const res = await socialPhoneApi.sendDm(
      props.gameKey,
      payload.npcKey,
      payload.text,
      props.actorUid || undefined,
    )
    if (phoneView.value) {
      const bucket = phoneView.value.threads[payload.npcKey] || []
      const updatedThread = [...bucket, res.player_message, ...res.replies]
      phoneView.value.threads[payload.npcKey] = updatedThread
      const contact = phoneView.value.contacts.find(c => c.npc_key === payload.npcKey)
      if (contact) {
        contact.last_message = updatedThread[updatedThread.length - 1] || null
        contact.message_count = updatedThread.length
      }
      phoneView.value.unread_count = res.unread_count
    }
    emit('unread-change', res.unread_count)
    if (Array.isArray(res.affection_changes) && res.affection_changes.length > 0) {
      emit('refresh-game')
    }
  } catch (err) {
    actionError.value = errorMessage(err)
  } finally {
    sendingDm.value = false
  }
}

async function onCreateMoment(payload: { content: string; location: string; photo_data: string }) {
  if (!props.gameKey || creatingMoment.value) return
  creatingMoment.value = true
  actionError.value = ''
  try {
    const res = await socialPhoneApi.createMoment(props.gameKey, payload)
    replaceMoment(res.post)
    composeOpen.value = false
    emit('unread-change', res.unread_count)
    emit('refresh-game')
  } catch (err) {
    actionError.value = errorMessage(err)
  } finally {
    creatingMoment.value = false
  }
}

async function onGenerateMoment(npcKey: string) {
  if (!props.gameKey || generatingMoment.value) return
  generatingMoment.value = true
  actionError.value = ''
  try {
    const res = await socialPhoneApi.generateNpcMoment(props.gameKey, npcKey || undefined)
    replaceMoment(res.post)
    emit('unread-change', res.unread_count)
  } catch (err) {
    actionError.value = errorMessage(err)
  } finally {
    generatingMoment.value = false
  }
}

async function onToggleLike(postId: string) {
  if (!props.gameKey || likeBusyIds[postId]) return
  likeBusyIds[postId] = true
  actionError.value = ''
  try {
    const res = await socialPhoneApi.toggleLike(props.gameKey, postId, props.actorUid || undefined)
    replaceMoment(res.post)
  } catch (err) {
    actionError.value = errorMessage(err)
  } finally {
    likeBusyIds[postId] = false
  }
}

async function onAddComment(payload: { postId: string; content: string; replyToId?: string | null }) {
  if (!props.gameKey || commentBusyIds[payload.postId]) return
  commentBusyIds[payload.postId] = true
  actionError.value = ''
  try {
    const res = await socialPhoneApi.addComment(
      props.gameKey,
      payload.postId,
      payload.content,
      payload.replyToId,
      props.actorUid || undefined,
    )
    replaceMoment(res.post)
    emit('unread-change', res.unread_count)
  } catch (err) {
    actionError.value = errorMessage(err)
  } finally {
    commentBusyIds[payload.postId] = false
  }
}

async function onGeneratePhoto(postId: string) {
  if (!props.gameKey || photoBusyIds[postId]) return
  photoBusyIds[postId] = true
  actionError.value = ''
  try {
    const res = await socialPhoneApi.generateMomentPhoto(props.gameKey, postId)
    replaceMoment(res.post)
  } catch (err) {
    actionError.value = errorMessage(err)
  } finally {
    photoBusyIds[postId] = false
  }
}

async function onGenerateSchedule(npcKey: string) {
  if (!props.gameKey || !npcKey || generatingSchedule.value) return
  generatingSchedule.value = true
  actionError.value = ''
  try {
    const res = await socialPhoneApi.generateSchedule(props.gameKey, npcKey)
    if (phoneView.value) {
      phoneView.value.schedule[res.npc_key] = res.items
    }
  } catch (err) {
    actionError.value = errorMessage(err)
  } finally {
    generatingSchedule.value = false
  }
}

function onOpenStage(npcKey: string) {
  emit('open-stage', npcKey)
  closeDrawer()
}

function onMeetCharacter(payload: { npcKey: string; npcName: string; location: string; title: string }) {
  emit('meet-character', payload)
  closeDrawer()
}
</script>

<template>
  <DfModal
    :open="open"
    width="max-w-2xl"
    :title="t('socialPhone.title')"
    :subtitle="t('socialPhone.subtitle')"
    @update:open="onOpenChange"
    @close="emit('close')"
  >
    <div class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)]/70">
        <DfTabs v-model="activeTab" :items="tabItems" size="sm" />
        <DfButton
          size="xs"
          variant="ghost"
          :loading="loading"
          :aria-label="t('socialPhone.refreshBtn')"
          data-testid="phone-refresh-btn"
          @click="loadView"
        >
          <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('socialPhone.refreshBtn') }}</span>
        </DfButton>
      </div>

      <DfAlert v-if="actionError" variant="danger">
        {{ actionError }}
      </DfAlert>

      <DfLoadingState
        :loading="loading"
        :loaded="loaded"
        :error="loadError"
        variant="list"
        :count="4"
        min-height="min-h-[320px]"
        @retry="loadView"
      >
        <DfEmptyState
          v-if="phoneView && !phoneView.enabled"
          :icon="Smartphone"
          :title="t('socialPhone.disabledTitle')"
          :description="t('socialPhone.disabledDesc')"
        />

        <PhoneDmTab
          v-else-if="activeTab === 'dm'"
          v-model:selected-npc-key="selectedNpcKey"
          :game-key="gameKey"
          :contacts="contacts"
          :threads="threads"
          :sending="sendingDm"
          @send="onSendDm"
          @speak="emit('speak', $event)"
          @open-stage="onOpenStage"
        />

        <PhoneMomentsTab
          v-else-if="activeTab === 'moments'"
          v-model:compose-open="composeOpen"
          :game-key="gameKey"
          :moments="moments"
          :contacts="contacts"
          :current-actor-uid="actorUid"
          :generating-moment="generatingMoment"
          :creating-moment="creatingMoment"
          :photo-busy-ids="photoBusyIds"
          :like-busy-ids="likeBusyIds"
          :comment-busy-ids="commentBusyIds"
          @create-moment="onCreateMoment"
          @generate-moment="onGenerateMoment"
          @toggle-like="onToggleLike"
          @add-comment="onAddComment"
          @generate-photo="onGeneratePhoto"
        />

        <PhoneScheduleTab
          v-else
          v-model:selected-npc-key="selectedNpcKey"
          :contacts="contacts"
          :schedule="schedule"
          :generating="generatingSchedule"
          @generate="onGenerateSchedule"
          @meet-character="onMeetCharacter"
        />
      </DfLoadingState>
    </div>
  </DfModal>
</template>

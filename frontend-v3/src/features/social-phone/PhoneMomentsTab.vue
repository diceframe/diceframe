<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import {
  Heart,
  Image as ImageIcon,
  MapPin,
  MessageSquare,
  PenSquare,
  RefreshCw,
  Reply,
  Send,
  Sparkles,
  X,
} from 'lucide-vue-next'
import type { PhoneContact, PhoneMomentPost } from '@/api/modules/socialPhone'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import PhoneAvatar from './PhoneAvatar.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import MomentComposeModal from './MomentComposeModal.vue'
import { useAppLocale } from '@/lib/i18n'

const composeOpen = defineModel<boolean>('composeOpen', { default: false })

const props = withDefaults(defineProps<{
  gameKey: string
  moments: PhoneMomentPost[]
  contacts: PhoneContact[]
  currentActorUid?: string
  generatingMoment?: boolean
  creatingMoment?: boolean
  photoBusyIds?: Record<string, boolean>
  likeBusyIds?: Record<string, boolean>
  commentBusyIds?: Record<string, boolean>
}>(), {
  currentActorUid: '',
  generatingMoment: false,
  creatingMoment: false,
  photoBusyIds: () => ({}),
  likeBusyIds: () => ({}),
  commentBusyIds: () => ({}),
})

const emit = defineEmits<{
  'create-moment': [payload: { content: string; location: string; photo_data: string }]
  'generate-moment': [npcKey: string]
  'toggle-like': [postId: string]
  'add-comment': [payload: { postId: string; content: string; replyToId?: string | null }]
  'generate-photo': [postId: string]
}>()

const { t } = useAppLocale()
const selectedNpcKey = ref('')
const photoUrls = reactive<Record<string, string>>({})
const photoFailed = reactive<Record<string, boolean>>({})
const commentDrafts = reactive<Record<string, string>>({})
const replyTargets = reactive<Record<string, { id: string; authorName: string } | null>>({})

let disposed = false
const photoVersions = new Map<string, number>()

const npcOptions = computed(() => [
  { value: '', label: t('socialPhone.anyCharacterOption') },
  ...props.contacts.map(c => ({ value: c.npc_key, label: c.name })),
])

function contactByKey(npcKey: string): PhoneContact | null {
  return props.contacts.find(c => c.npc_key === npcKey) || null
}

function hasPlayerLiked(post: PhoneMomentPost): boolean {
  return post.likes.some(like => {
    if (like.author_type !== 'player') return false
    if (props.currentActorUid) return like.author_id === props.currentActorUid
    return true
  })
}

function formatLikes(post: PhoneMomentPost): string {
  return post.likes.map(l => l.author_name).join(', ')
}

function replyAuthorName(post: PhoneMomentPost, replyToId: string | null): string {
  if (!replyToId) return ''
  const target = post.comments.find(c => c.id === replyToId)
  return target ? target.author_name : ''
}

function timeBadge(post: PhoneMomentPost): string {
  if (post.round_created > 0) return `R${post.round_created}`
  if (!post.created_at) return ''
  const parsed = new Date(post.created_at)
  if (Number.isNaN(parsed.getTime())) return ''
  return parsed.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

async function loadPostPhoto(post: PhoneMomentPost) {
  if (!post.photo_asset_id || !props.gameKey) return
  if (photoUrls[post.id]) return
  const nextVersion = (photoVersions.get(post.id) || 0) + 1
  photoVersions.set(post.id, nextVersion)
  photoFailed[post.id] = false
  try {
    const apiPath = `/games/${encodeURIComponent(props.gameKey)}/generated-images/${encodeURIComponent(post.photo_asset_id)}`
    const url = await resolveAuthBlobUrl(apiPath)
    if (disposed || photoVersions.get(post.id) !== nextVersion) return
    photoUrls[post.id] = url
  } catch {
    if (disposed || photoVersions.get(post.id) !== nextVersion) return
    photoFailed[post.id] = true
  }
}

watch(
  () => props.moments.map(m => `${m.id}:${m.photo_asset_id || ''}`).join('|'),
  () => {
    for (const post of props.moments) {
      if (post.photo_asset_id) {
        void loadPostPhoto(post)
      }
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  disposed = true
  photoVersions.clear()
})

function setReplyTarget(postId: string, commentId: string, authorName: string) {
  replyTargets[postId] = { id: commentId, authorName }
}

function clearReplyTarget(postId: string) {
  replyTargets[postId] = null
}

function submitComment(postId: string) {
  const content = (commentDrafts[postId] || '').trim()
  if (!content || props.commentBusyIds[postId]) return
  const replyToId = replyTargets[postId]?.id || null
  commentDrafts[postId] = ''
  replyTargets[postId] = null
  emit('add-comment', { postId, content, replyToId })
}

function onCreateSubmit(payload: { content: string; location: string; photo_data: string }) {
  emit('create-moment', payload)
}
</script>

<template>
  <div class="space-y-3.5">
    <!-- Action bar -->
    <div class="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75 p-2.5">
      <DfButton
        size="sm"
        variant="primary"
        data-testid="phone-open-compose-btn"
        @click="composeOpen = true"
      >
        <PenSquare class="h-3.5 w-3.5" aria-hidden="true" />
        <span>{{ t('socialPhone.composeMomentBtn') }}</span>
      </DfButton>

      <div class="flex flex-wrap items-center gap-2">
        <DfSelect
          v-if="contacts.length > 1"
          v-model="selectedNpcKey"
          size="sm"
          :options="npcOptions"
          :aria-label="t('socialPhone.selectAuthorNpcLabel')"
          class="w-36"
        />
        <DfButton
          size="sm"
          variant="accent-soft"
          :loading="generatingMoment"
          :disabled="!contacts.length || generatingMoment"
          data-testid="phone-generate-moment-btn"
          @click="emit('generate-moment', selectedNpcKey)"
        >
          <RefreshCw class="h-3.5 w-3.5" :class="generatingMoment ? 'animate-spin' : ''" aria-hidden="true" />
          <span>{{ t('socialPhone.generateMomentBtn') }}</span>
        </DfButton>
      </div>
    </div>

    <DfEmptyState
      v-if="!moments.length"
      :icon="Sparkles"
      :title="t('socialPhone.momentsEmptyTitle')"
      :description="t('socialPhone.momentsEmptyDesc')"
    />

    <!-- Feed cards -->
    <article
      v-for="post in moments"
      :key="post.id"
      :data-testid="`phone-moment-${post.id}`"
      class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 p-4 space-y-3"
    >
      <header class="flex items-start justify-between gap-3">
        <div class="flex items-center gap-2.5 min-w-0">
          <PhoneAvatar
            :standing-portrait="post.author_type === 'npc' ? contactByKey(post.author_id)?.standing_portrait : null"
            :portrait="post.author_type === 'npc' ? contactByKey(post.author_id)?.portrait : null"
            :game-key="gameKey"
            :name="post.author_name"
            :size="38"
          />
          <div class="min-w-0">
            <div class="flex items-center gap-2 min-w-0">
              <span class="truncate text-[14px] font-semibold text-[var(--text-primary)]">
                {{ post.author_name }}
              </span>
              <DfBadge
                v-if="post.author_type === 'player'"
                variant="accent"
                size="sm"
              >
                {{ t('socialPhone.authorYouBadge') }}
              </DfBadge>
            </div>
            <div class="flex flex-wrap items-center gap-2 text-[12px] text-[var(--text-muted)]">
              <span v-if="post.location" class="inline-flex items-center gap-1">
                <MapPin class="h-3 w-3 shrink-0" aria-hidden="true" />
                <span>{{ post.location }}</span>
              </span>
              <span v-if="timeBadge(post)">{{ timeBadge(post) }}</span>
            </div>
          </div>
        </div>
      </header>

      <p class="text-[14.5px] leading-relaxed text-[var(--text-primary)] whitespace-pre-wrap break-words">
        {{ post.content }}
      </p>

      <!-- Photo section -->
      <div v-if="post.photo_asset_id" class="overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60">
        <img
          v-if="photoUrls[post.id]"
          :src="photoUrls[post.id]"
          :alt="post.photo_description || post.content"
          class="max-h-72 w-full object-cover"
        >
        <div
          v-else-if="photoFailed[post.id]"
          class="flex items-center justify-between gap-2 px-3 py-3 text-[12.5px] text-[var(--text-muted)]"
        >
          <span>{{ t('socialPhone.photoLoadFailed') }}</span>
          <DfButton size="xs" variant="outline" @click="loadPostPhoto(post)">
            {{ t('socialPhone.retryBtn') }}
          </DfButton>
        </div>
        <div
          v-else
          class="flex items-center justify-center py-8 text-[12.5px] text-[var(--text-muted)]"
        >
          {{ t('socialPhone.photoLoading') }}
        </div>
      </div>

      <div
        v-else-if="post.photo_description"
        class="rounded-xl border border-dashed border-[var(--border-default)] bg-[var(--bg-surface-2)]/55 p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
      >
        <div class="flex items-start gap-2.5 min-w-0">
          <div class="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-[var(--bg-surface-3)] text-[var(--text-muted)]">
            <ImageIcon class="h-4 w-4" aria-hidden="true" />
          </div>
          <div class="min-w-0 space-y-0.5">
            <p class="text-[12px] font-semibold text-[var(--text-secondary)]">
              {{ t('socialPhone.photoPlaceholderTitle') }}
            </p>
            <p class="text-[12.5px] leading-relaxed text-[var(--text-muted)] break-words">
              {{ post.photo_description }}
            </p>
          </div>
        </div>
        <DfButton
          size="xs"
          variant="accent-soft"
          :loading="photoBusyIds[post.id]"
          :disabled="photoBusyIds[post.id]"
          :data-testid="`phone-photo-gen-${post.id}`"
          class="shrink-0"
          @click="emit('generate-photo', post.id)"
        >
          <Sparkles class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('socialPhone.generatePhotoBtn') }}</span>
        </DfButton>
      </div>

      <!-- Actions row -->
      <div class="flex flex-wrap items-center gap-2 pt-1 border-t border-[var(--border-subtle)]/70">
        <DfButton
          size="xs"
          :variant="hasPlayerLiked(post) ? 'accent-soft' : 'ghost'"
          :aria-pressed="hasPlayerLiked(post)"
          :loading="likeBusyIds[post.id]"
          :data-testid="`phone-like-${post.id}`"
          @click="emit('toggle-like', post.id)"
        >
          <Heart class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('socialPhone.likeBtn') }}</span>
          <span v-if="post.likes.length" class="font-mono text-[11.5px]">{{ post.likes.length }}</span>
        </DfButton>
        <DfBadge variant="neutral" size="sm">
          <MessageSquare class="h-3 w-3" aria-hidden="true" />
          <span>{{ post.comments.length }}</span>
        </DfBadge>
      </div>

      <!-- Likes list -->
      <div
        v-if="post.likes.length"
        class="flex items-center gap-1.5 rounded-lg bg-[var(--bg-surface-2)]/65 px-2.5 py-1.5 text-[12.5px] text-[var(--text-secondary)]"
      >
        <Heart class="h-3 w-3 shrink-0 text-[var(--accent-strong)]" aria-hidden="true" />
        <span class="break-words">{{ formatLikes(post) }}</span>
      </div>

      <!-- Comments -->
      <div class="space-y-2">
        <div
          v-if="post.comments.length"
          class="space-y-1.5 rounded-xl bg-[var(--bg-surface-2)]/50 p-2.5"
        >
          <div
            v-for="comment in post.comments"
            :key="comment.id"
            class="flex items-start justify-between gap-2 text-[13px] leading-relaxed"
          >
            <div class="flex items-start gap-2 min-w-0">
              <PhoneAvatar
                :standing-portrait="comment.author_type === 'npc' ? contactByKey(comment.author_id)?.standing_portrait : null"
                :portrait="comment.author_type === 'npc' ? contactByKey(comment.author_id)?.portrait : null"
                :game-key="gameKey"
                :name="comment.author_name"
                :size="22"
                class="mt-0.5"
              />
              <div class="min-w-0 break-words">
                <span class="font-semibold text-[var(--text-primary)]">{{ comment.author_name }}</span>
                <span v-if="replyAuthorName(post, comment.reply_to_id)" class="text-[var(--text-muted)]">
                  {{ ` ${t('socialPhone.replyToPrefix')} ${replyAuthorName(post, comment.reply_to_id)}` }}
                </span>
                <span class="text-[var(--text-muted)]">: </span>
                <span class="text-[var(--text-secondary)]">{{ comment.content }}</span>
              </div>
            </div>
            <DfButton
              size="xs"
              variant="ghost"
              class="h-6 px-1.5 shrink-0 text-[11.5px]"
              :aria-label="t('socialPhone.replyCommentBtn')"
              :data-testid="`phone-reply-${comment.id}`"
              @click="setReplyTarget(post.id, comment.id, comment.author_name)"
            >
              <Reply class="h-3 w-3" aria-hidden="true" />
            </DfButton>
          </div>
        </div>

        <div
          v-if="replyTargets[post.id]"
          class="flex items-center justify-between gap-2 rounded-lg border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/50 px-2.5 py-1 text-[12px] text-[var(--accent-strong)]"
        >
          <span class="truncate">
            {{ t('socialPhone.replyingTo', { name: replyTargets[post.id]?.authorName }) }}
          </span>
          <DfButton
            size="icon"
            variant="ghost"
            class="h-5 w-5 rounded"
            :aria-label="t('socialPhone.cancelReplyBtn')"
            @click="clearReplyTarget(post.id)"
          >
            <X class="h-3 w-3" aria-hidden="true" />
          </DfButton>
        </div>

        <form class="flex items-center gap-2" @submit.prevent="submitComment(post.id)">
          <DfInput
            v-model="commentDrafts[post.id]"
            :disabled="commentBusyIds[post.id]"
            :placeholder="t('socialPhone.commentPlaceholder')"
            :aria-label="t('socialPhone.commentPlaceholder')"
            :data-testid="`phone-comment-input-${post.id}`"
            class="h-9 flex-1 min-w-0 text-[13.5px]"
          />
          <DfButton
            type="submit"
            size="sm"
            variant="outline"
            :loading="commentBusyIds[post.id]"
            :disabled="!(commentDrafts[post.id] || '').trim() || commentBusyIds[post.id]"
            :data-testid="`phone-comment-submit-${post.id}`"
            :aria-label="t('socialPhone.commentSendBtn')"
          >
            <Send class="h-3.5 w-3.5" aria-hidden="true" />
            <span>{{ t('socialPhone.commentSendBtn') }}</span>
          </DfButton>
        </form>
      </div>
    </article>

    <MomentComposeModal
      v-model:open="composeOpen"
      :submitting="creatingMoment"
      @submit="onCreateSubmit"
    />
  </div>
</template>

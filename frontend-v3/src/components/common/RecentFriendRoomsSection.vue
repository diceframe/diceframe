<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Globe, Link2, RefreshCw, Trash2, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { ApiError, errorMessage } from '@/api/client'
import {
  listRecentFriendRooms,
  removeRecentFriendRoom,
  type RecentFriendRoom,
} from '@/features/peer/guestSession'
import { openGuestRelayFromInvite } from '@/features/peer/guestRelayApi'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const emit = defineEmits<{
  'update-link': [room: RecentFriendRoom]
}>()

const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()

const rooms = ref<RecentFriendRoom[]>([])
const connectingId = ref('')
const failedRoomId = ref('')

function reload() {
  rooms.value = listRecentFriendRooms()
}

function formatTime(ts: number): string {
  try {
    return new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(ts))
  } catch {
    return ''
  }
}

async function reconnect(room: RecentFriendRoom) {
  if (!room.inviteUrl || connectingId.value) {
    emit('update-link', room)
    return
  }
  connectingId.value = room.id
  failedRoomId.value = ''
  try {
    const { session, seatToken } = await openGuestRelayFromInvite(room.inviteUrl)
    const query: Record<string, string> = { game: session.gameKey, share: '1' }
    if (seatToken) query.seat = seatToken
    await router.push({ path: session.routePath, query })
  } catch (err) {
    failedRoomId.value = room.id
    if (err instanceof ApiError && (err.code === 'guest_relay_host_unreachable' || err.code === 'guest_relay_game_not_found')) {
      toast.error(t('recentFriendRoomHostOffline'))
    } else {
      toast.error(errorMessage(err))
    }
  } finally {
    connectingId.value = ''
  }
}

function removeRoom(id: string) {
  rooms.value = removeRecentFriendRoom(id)
}

defineExpose({ reload })
onMounted(reload)
</script>

<template>
  <section v-if="rooms.length" data-testid="recent-friend-rooms" class="space-y-2.5">
    <div class="flex items-center justify-between gap-2">
      <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-secondary)]">
        <Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('recentFriendRoomsTitle') }}</span>
      </div>
      <span class="text-[11px] text-[var(--text-muted)]">{{ t('recentFriendRoomsHint') }}</span>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
      <div
        v-for="room in rooms"
        :key="room.id"
        class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 flex flex-col justify-between gap-2.5"
      >
        <div class="space-y-1 min-w-0">
          <div class="flex items-center justify-between gap-2">
            <span class="font-semibold text-sm text-[var(--text-primary)] truncate">{{ room.worldName }}</span>
            <span class="inline-flex items-center gap-1 rounded-full bg-[var(--bg-surface-2)] px-2 py-0.5 text-[10px] text-[var(--text-muted)] shrink-0">
              <Globe class="h-2.5 w-2.5" />
              <span>{{ formatTime(room.lastPlayedAt) }}</span>
            </span>
          </div>
          <p class="font-mono text-[11px] text-[var(--text-muted)] truncate">{{ room.remoteOrigin }}</p>
          <p v-if="room.actorName" class="text-xs text-[var(--text-secondary)] truncate">
            {{ t('recentFriendRoomActor', { name: room.actorName }) }}
          </p>
        </div>

        <div v-if="failedRoomId === room.id" class="rounded-lg bg-[var(--warning-soft)] px-2.5 py-1.5 text-[11px] text-[var(--warning)]">
          {{ t('recentFriendRoomHostOffline') }}
        </div>

        <div class="flex items-center justify-between gap-2 pt-1">
          <div class="flex items-center gap-1.5">
            <DfButton
              size="xs"
              variant="primary"
              :loading="connectingId === room.id"
              @click="reconnect(room)"
            >
              <RefreshCw class="h-3 w-3" />
              <span>{{ t('recentFriendRoomReconnect') }}</span>
            </DfButton>
            <DfButton
              v-if="failedRoomId === room.id"
              size="xs"
              variant="outline"
              @click="emit('update-link', room)"
            >
              <Link2 class="h-3 w-3" />
              <span>{{ t('recentFriendRoomUpdateLink') }}</span>
            </DfButton>
          </div>
          <DfButton
            size="xs"
            variant="ghost"
            :aria-label="t('delete')"
            @click="removeRoom(room.id)"
          >
            <Trash2 class="h-3.5 w-3.5 text-[var(--text-muted)]" />
          </DfButton>
        </div>
      </div>
    </div>
  </section>
</template>

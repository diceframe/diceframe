<script setup lang="ts">
import MarketInstallProgress from '@/components/MarketInstallProgress.vue'
import { storeTransferKey } from '@/composables/marketTransfer'
import { ref } from 'vue'
import DfModal from '@/components/ui/DfModal.vue'
import StoreCover from './StoreCover.vue'
import { Bookmark, Download, Heart, Star } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { Listing, StoreStatus } from './communityStores'

const details = ref(false)
const { t } = useAppLocale()
defineProps<{
  storeId: string
  row: Listing
  stats: Listing['stats']
  status?: StoreStatus
  busy: boolean
  synced?: boolean
  installing?: boolean
  saved: boolean
}>()
defineEmits<{ bookmark: []; vote: [stars?: number]; install: [] }>()
</script>

<template>
  <article class="group flex min-w-0 flex-col overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--glass-bg)]">
    <DfButton
      variant="ghost" size="xs"
      class="block h-auto w-full rounded-none border-0 p-0 text-left outline-none hover:bg-transparent focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--accent-strong)]"
      data-testid="community-cover-trigger" :aria-label="t('details') + ' · ' + row.name" @click="details = true"
    >
      <StoreCover :store-id="storeId" :row="row" />
    </DfButton>
    <div class="flex min-w-0 flex-1 flex-col gap-3 p-4">
      <div class="flex flex-wrap items-start gap-2">
        <div class="min-w-0 flex-1 basis-36 break-words">
          <h3 class="font-semibold">
            <DfButton variant="ghost" size="xs" class="h-auto whitespace-normal break-words px-0 py-0 text-left text-base font-semibold hover:bg-transparent hover:underline" @click="details = true">
              {{ row.name }}
            </DfButton>
          </h3>
          <p class="break-all text-xs text-[var(--text-muted)]">{{ row.id }} · {{ row.version }}</p>
        </div>
        <div class="flex items-center gap-2">
          <DfButton
            size="icon" data-testid="bookmark" :variant="saved ? 'accent-soft' : 'ghost'"
            :disabled="busy || (row.state === 'blocked' && !!synced && !saved)"
            :aria-label="t('storeBookmark')" :title="t('storeBookmark')" :aria-pressed="saved" @click="$emit('bookmark')"
          >
            <Bookmark class="h-4 w-4" :fill="saved ? 'currentColor' : 'none'" />
          </DfButton>
          <DfButton v-if="row.state === 'install' || row.state === 'update'" size="sm" :disabled="busy" :loading="installing" variant="primary" @click="$emit('install')">
            {{ row.state === 'install' ? t('install') : t('update') }}
          </DfButton>
          <DfBadge v-else :variant="row.state === 'installed' ? 'success' : 'warning'" size="md">
            {{ row.state === 'installed' ? t('installed') : row.state === 'blocked' ? t('storeBlocked') : t('storeConflict') }}
          </DfBadge>
        </div>
      </div>
      <MarketInstallProgress v-if="installing" class="relative z-10" :transfer-key="storeTransferKey(storeId, row.id)" :label="t(row.state === 'update' ? 'updateInProgress' : 'installInProgress')" />
      <p v-if="row.description" class="line-clamp-3 break-words text-sm text-[var(--text-secondary)]">{{ row.description }}</p>
      <div class="mt-auto flex flex-wrap items-center gap-x-4 gap-y-1 text-xs tabular-nums text-[var(--text-secondary)]">
        <span v-if="stats.downloads_total != null" class="inline-flex items-center gap-1.5" :title="t('hubDownloads')">
          <Download class="h-3.5 w-3.5" /><span class="sr-only">{{ t('hubDownloads') }}</span>{{ stats.downloads_total }}
        </span>
        <DfButton
          v-if="status?.connected && !status.personal_unavailable && status.features.includes('likes') && row.state !== 'blocked'"
          data-testid="like" size="xs" :disabled="busy" :variant="status.personal[row.id]?.liked ? 'accent-soft' : 'outline'"
          :aria-label="t('hubLikes')" :aria-pressed="!!status.personal[row.id]?.liked" @click="$emit('vote')"
        >
          <Heart class="h-3.5 w-3.5" :fill="status.personal[row.id]?.liked ? 'currentColor' : 'none'" />{{ stats.likes }}
        </DfButton>
        <span v-else-if="stats.likes != null" class="inline-flex items-center gap-1.5" :title="t('hubLikes')">
          <Heart class="h-3.5 w-3.5" /><span class="sr-only">{{ t('hubLikes') }}</span>{{ stats.likes }}
        </span>
        <span v-if="stats.rating_average != null" class="inline-flex items-center gap-1.5" :title="t('hubRating')">
          <Star class="h-3.5 w-3.5" /><span class="sr-only">{{ t('hubRating') }}</span>{{ Number(stats.rating_average.toFixed(1)) }} ({{ stats.rating_count }})
        </span>
        <div v-if="status?.connected && !status.personal_unavailable && status.features.includes('ratings') && row.state !== 'blocked'" class="flex flex-wrap items-center sm:ml-auto">
          <span class="mr-1">{{ t('storeMyRating') }}</span>
          <div class="flex items-center">
            <DfButton
              v-for="n in 5" :key="n" :data-testid="'stars-' + n" size="xs" variant="ghost" class="w-8 px-0"
              :disabled="busy" :aria-pressed="status.personal[row.id]?.rating === n"
              :title="status.personal[row.id]?.rating === n ? t('storeUnrate') : t('storeRate', { n })"
              :aria-label="status.personal[row.id]?.rating === n ? t('storeUnrate') : t('storeRate', { n })"
              @click="$emit('vote', n)"
            >
              <Star class="h-4 w-4" :class="{ 'fill-current text-[var(--accent-strong)]': n <= (status.personal[row.id]?.rating ?? 0) }" />
            </DfButton>
          </div>
        </div>
      </div>
    </div>
    <DfModal :open="details" :title="row.name" size="lg" @close="details = false">
      <StoreCover v-if="details" class="rounded-xl" :store-id="storeId" :row="row" />
      <p class="mt-4 break-all text-xs text-[var(--text-muted)]">{{ row.id }} · {{ row.version }}</p>
      <p class="mt-2 whitespace-pre-wrap break-words text-sm">{{ row.description || t('noDescription') }}</p>
      <template #footer>
        <DfButton variant="outline" @click="details = false">{{ t('close') }}</DfButton>
        <DfButton v-if="row.state === 'install' || row.state === 'update'" :disabled="busy" variant="primary" @click="details = false; $emit('install')">
          {{ row.state === 'install' ? t('install') : t('update') }}
        </DfButton>
      </template>
    </DfModal>
  </article>
</template>

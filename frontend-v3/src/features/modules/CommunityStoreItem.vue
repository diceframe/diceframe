<script setup lang="ts">
import { Bookmark, Download, Heart, Star } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { Listing, StoreStatus } from './communityStores'

const { t } = useAppLocale()
defineProps<{
  row: Listing
  stats: Listing['stats']
  status?: StoreStatus
  busy: boolean
  saved: boolean
}>()
defineEmits<{ bookmark: []; vote: [stars?: number]; install: [] }>()
</script>

<template>
  <article class="min-w-0 space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--glass-bg)] p-3 sm:p-4">
    <div class="flex flex-wrap items-start gap-2">
      <div class="min-w-0 flex-1 basis-48 break-words">
        <h3 class="font-semibold">{{ row.name }}</h3>
        <p class="text-xs text-[var(--text-muted)]">{{ row.id }} · {{ row.version }}</p>
      </div>
      <div class="flex items-center gap-2">
        <DfButton
          size="icon" data-testid="bookmark" :variant="saved ? 'accent-soft' : 'ghost'" :disabled="busy"
          :aria-label="t('storeBookmark')" :title="t('storeBookmark')" :aria-pressed="saved" @click="$emit('bookmark')"
        >
          <Bookmark class="h-4 w-4" :fill="saved ? 'currentColor' : 'none'" />
        </DfButton>
        <DfButton v-if="row.state === 'install' || row.state === 'update'" size="sm" :disabled="busy" variant="primary" @click="$emit('install')">
          {{ row.state === 'install' ? t('install') : t('update') }}
        </DfButton>
        <DfBadge v-else :variant="row.state === 'installed' ? 'success' : 'warning'" size="md">
          {{ row.state === 'installed' ? t('installed') : row.state === 'blocked' ? t('storeBlocked') : t('storeConflict') }}
        </DfBadge>
      </div>
    </div>
    <p v-if="row.description" class="break-words text-sm text-[var(--text-secondary)]">{{ row.description }}</p>
    <div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs tabular-nums text-[var(--text-secondary)]">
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
      <div v-if="status?.connected && !status.personal_unavailable && status.features.includes('ratings') && row.state !== 'blocked'" class="flex items-center sm:ml-auto">
        <span class="mr-1">{{ t('storeMyRating') }}</span>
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
  </article>
</template>

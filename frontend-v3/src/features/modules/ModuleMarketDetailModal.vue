<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { AlertTriangle, ArrowRight, CloudDownload, Globe, Heart, ShieldCheck, Star, Tag, User } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'
import type { ModuleMarketItem } from './api'

defineProps<{
  item: ModuleMarketItem | null
  busy?: boolean
}>()

const emit = defineEmits<{
  close: []
  install: [item: ModuleMarketItem]
}>()

const { t } = useAppLocale()

function shortRuleset(target: string): string {
  const s = String(target || '').trim()
  return s.includes(':') ? s.split(':').slice(1).join(':') : s
}
</script>

<template>
  <DfModal :open="Boolean(item)" :title="item?.name || ''" width="max-w-xl" @close="emit('close')">
    <div v-if="item" class="space-y-4 text-xs">
      <!-- Badges & Telemetry -->
      <div class="flex flex-wrap items-center gap-2">
        <span
          v-if="item.trust_level === 'official' || item.trust_level === 'verified'"
          class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--accent-strong)] font-semibold"
        >
          <ShieldCheck class="h-3.5 w-3.5" />
          <span>{{ item.trust_level }}</span>
        </span>
        <span class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-2)] font-mono text-[var(--text-secondary)]">
          v{{ item.latest_version || item.version }}
        </span>
        <span v-if="item.author" class="inline-flex items-center gap-1 text-[var(--text-muted)]">
          <User class="h-3.5 w-3.5" />{{ item.author }}
        </span>
        <span v-if="item.stats?.downloads_total" class="inline-flex items-center gap-1 text-[var(--text-secondary)] font-mono">
          <CloudDownload class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ item.stats.downloads_total }}
        </span>
        <span v-if="item.stats?.likes" class="inline-flex items-center gap-1 text-rose-400 font-mono">
          <Heart class="h-3.5 w-3.5" />{{ item.stats.likes }}
        </span>
        <span v-if="item.stats?.rating_average || item.stars" class="inline-flex items-center gap-1 text-[var(--accent-strong)] font-mono">
          <Star class="h-3.5 w-3.5" />{{ item.stats?.rating_average ? item.stats.rating_average.toFixed(1) : item.stars }}
        </span>
      </div>

      <!-- Compatibility / Verification Warning -->
      <div
        v-if="item.needs_core_update || item.verification_error"
        class="rounded-xl border border-[var(--warning)]/45 bg-[var(--warning-soft)] px-3.5 py-2.5 flex items-start gap-2 text-[var(--warning)]"
      >
        <AlertTriangle class="h-4 w-4 shrink-0 mt-0.5" />
        <span>{{ item.verification_error || t('modNeedsCoreUpdate') }}</span>
      </div>

      <!-- Full Description -->
      <p class="text-[13px] text-[var(--text-primary)] leading-relaxed whitespace-pre-wrap">
        {{ item.description || t('noDescription') }}
      </p>

      <!-- Ruleset Targets & Languages -->
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
        <div v-if="item.ruleset_targets?.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-1.5">
          <div class="text-[11px] font-semibold text-[var(--text-muted)]">{{ t('ruleSystem') }}</div>
          <div class="flex flex-wrap gap-1.5">
            <span
              v-for="rt in item.ruleset_targets"
              :key="rt"
              class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-secondary)]"
            >
              {{ shortRuleset(rt) }}
            </span>
          </div>
        </div>
        <div v-if="item.languages?.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-1.5">
          <div class="text-[11px] font-semibold text-[var(--text-muted)] inline-flex items-center gap-1">
            <Globe class="h-3 w-3" />{{ t('languageAriaLabel') }}
          </div>
          <div class="flex flex-wrap gap-1.5">
            <span
              v-for="lang in item.languages"
              :key="lang"
              class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]"
            >
              {{ lang }}
            </span>
          </div>
        </div>
      </div>

      <!-- Tags -->
      <div v-if="item.tags?.length" class="flex flex-wrap items-center gap-1.5">
        <Tag class="h-3.5 w-3.5 text-[var(--text-muted)]" />
        <span
          v-for="tag in item.tags"
          :key="tag"
          class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]"
        >
          #{{ tag }}
        </span>
      </div>

      <div class="text-[11px] font-mono text-[var(--text-muted)]">ID: {{ item.id }}</div>
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('close') }}</DfButton>
      <RouterLink v-if="item?.installed" :to="{ name: 'module-detail', params: { moduleId: item.id } }" @click="emit('close')">
        <DfButton variant="outline"><span>{{ t('open') }}</span><ArrowRight class="h-4 w-4" /></DfButton>
      </RouterLink>
      <DfButton
        v-if="item"
        variant="primary"
        :loading="busy"
        :disabled="item.installed && !item.update_available"
        @click="emit('install', item)"
      >
        <CloudDownload class="h-4 w-4" />
        <span>{{ item.installed ? (item.update_available ? t('modUpdateAll') : t('installed')) : t('install') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>

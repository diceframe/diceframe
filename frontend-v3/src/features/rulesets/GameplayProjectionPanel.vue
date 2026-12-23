<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowLeft, Puzzle, RefreshCw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { rulesetsApi } from './api'
import GameplayDeclarativeNode from './GameplayDeclarativeNode.vue'

const props = defineProps<{
  modeId?: string
  gameKey?: string
  projection?: Record<string, unknown> | null
  diagnostic?: string
}>()

const emit = defineEmits<{ refresh: [] }>()
const { t } = useAppLocale()
const busy = ref(false)
const err = ref('')

const surfaces = computed<Record<string, unknown>[]>(() => {
  const view = props.projection?.view
  if (!view || typeof view !== 'object') return []
  const ui = (view as Record<string, unknown>).ui
  if (!ui || typeof ui !== 'object') return []
  const list = (ui as Record<string, unknown>).surfaces
  return Array.isArray(list) ? (list as Record<string, unknown>[]) : []
})

const serialized = computed(() => JSON.stringify(props.projection?.view ?? {}, null, 2))
const summaryEntries = computed(() => {
  const view = props.projection?.view
  if (!view || typeof view !== 'object') return []
  return Object.entries(view as Record<string, unknown>)
    .filter(([, v]) => v !== null && v !== undefined && typeof v !== 'object')
    .slice(0, 12)
})

function surfaceRoot(surface: Record<string, unknown>): Record<string, unknown> | null {
  return surface.root && typeof surface.root === 'object'
    ? (surface.root as Record<string, unknown>)
    : null
}

async function runAction(payload: { name: string; arguments: Record<string, unknown> }) {
  if (!payload.name || !props.gameKey || busy.value) return
  busy.value = true
  err.value = ''
  try {
    const res = await rulesetsApi.gameplayAction(props.gameKey, payload.name, payload.arguments)
    if (res?.ok === false) err.value = String(res.error || t('operationFailed'))
    else emit('refresh')
  } catch (e) {
    err.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="h-full overflow-y-auto px-4 md:px-8 py-8">
    <div class="mx-auto max-w-4xl space-y-5">
      <div class="flex items-center justify-between gap-3">
        <div class="space-y-1">
          <router-link to="/overview" class="inline-flex items-center gap-1.5 text-xs text-[var(--text-muted)] hover:text-[var(--accent-strong)]">
            <ArrowLeft class="h-3.5 w-3.5" />
            <span>{{ t('overview') }}</span>
          </router-link>
          <h1 class="df-display text-2xl font-bold text-[var(--text-primary)]">{{ modeId || 'Gameplay' }}</h1>
          <p class="text-xs text-[var(--text-muted)]">
            {{ projection ? t('gameplayProviderNotice') : t('gameplayUnsupportedHint') }}
          </p>
        </div>
        <DfButton size="sm" variant="outline" :loading="busy" @click="emit('refresh')">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
      </div>

      <p v-if="err" class="rounded-xl border border-[var(--danger)]/40 bg-[var(--danger)]/10 px-4 py-2.5 text-xs text-[var(--danger)]">
        {{ err }}
      </p>

      <template v-if="projection">
        <div v-if="surfaces.length" class="space-y-4">
          <section
            v-for="(surface, idx) in surfaces"
            :key="String(surface.slot || idx)"
            class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2.5"
          >
            <h2 class="text-xs font-semibold uppercase tracking-wider text-[var(--accent-strong)]">{{ surface.slot }}</h2>
            <GameplayDeclarativeNode v-if="surfaceRoot(surface)" :node="surfaceRoot(surface)!" @action="runAction" />
          </section>
        </div>
        <div v-else class="space-y-3">
          <div v-if="summaryEntries.length" class="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
            <div v-for="[k, v] in summaryEntries" :key="k" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3">
              <div class="text-[11px] text-[var(--text-muted)] truncate">{{ k }}</div>
              <div class="text-sm font-semibold text-[var(--text-primary)] truncate mt-0.5">{{ v }}</div>
            </div>
          </div>
          <details class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3">
            <summary class="text-xs font-medium text-[var(--text-muted)] cursor-pointer">{{ t('viewRawJson') }}</summary>
            <pre class="mt-2 text-xs font-mono text-[var(--text-secondary)] overflow-auto max-h-[55vh]">{{ serialized }}</pre>
          </details>
        </div>
      </template>

      <div v-else class="rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface-1)] p-8 text-center space-y-4">
        <div class="h-12 w-12 mx-auto rounded-2xl bg-[var(--accent-soft)] text-[var(--accent-strong)] grid place-items-center">
          <Puzzle class="h-6 w-6" />
        </div>
        <h2 class="df-display text-lg font-bold text-[var(--text-primary)]">{{ t('gameplayUnsupportedTitle') }}</h2>
        <p v-if="diagnostic" class="text-xs font-mono text-[var(--text-muted)] max-w-lg mx-auto">{{ diagnostic }}</p>
        <div class="flex items-center justify-center gap-2.5">
          <router-link to="/plugins">
            <DfButton variant="primary" size="sm">{{ t('plugins') }}</DfButton>
          </router-link>
          <router-link to="/overview">
            <DfButton variant="outline" size="sm">{{ t('overview') }}</DfButton>
          </router-link>
        </div>
      </div>
    </div>
  </div>
</template>

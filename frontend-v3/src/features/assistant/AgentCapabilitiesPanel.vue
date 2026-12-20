<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Search } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { getAssistantAgentCapabilities, type AgentCapability } from './api'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  gameKey?: string
}>()

const { t } = useAppLocale()

const FALLBACK_DOMAINS = [
  'creator', 'application', 'lorebook', 'worlds', 'games',
  'adventures', 'recovery', 'ruleset', 'settings', 'plugins',
]

const search = ref('')
const selectedDomain = ref('')
const capabilities = ref<AgentCapability[]>([])
const domains = ref<Array<{ domain: string; count?: number }> | null>(null)
const offset = ref(0)
const hasMore = ref(false)
const loading = ref(false)
const errorText = ref('')
const discoveryHint = ref('')
let requestSeq = 0

const domainOptions = computed(() => {
  if (domains.value) {
    return domains.value.map(d => ({
      value: d.domain,
      label: d.count !== undefined ? `${d.domain} (${d.count})` : d.domain,
    }))
  }
  return FALLBACK_DOMAINS.map(d => ({ value: d, label: d }))
})

async function load(reset = false) {
  if (reset) {
    capabilities.value = []
    offset.value = 0
    hasMore.value = false
    discoveryHint.value = ''
  }
  const reqOffset = offset.value
  const seq = ++requestSeq
  loading.value = true
  errorText.value = ''
  try {
    const res = await getAssistantAgentCapabilities({
      q: search.value.trim() || undefined,
      domain: selectedDomain.value || undefined,
      offset: reqOffset,
      game_key: props.gameKey || undefined,
    })
    if (seq !== requestSeq) return
    const page = res.capabilities || []
    if (reqOffset === 0) {
      capabilities.value = page
    } else {
      const seen = new Set(capabilities.value.map(c => `${c.name}:${c.version}`))
      capabilities.value = [
        ...capabilities.value,
        ...page.filter(c => !seen.has(`${c.name}:${c.version}`)),
      ]
    }
    if (res.domains) domains.value = res.domains
    offset.value = (typeof res.offset === 'number' ? res.offset : reqOffset) + page.length
    hasMore.value = res.has_more === true
    discoveryHint.value = typeof res.discovery_hint === 'string' ? res.discovery_hint : ''
  } catch (err) {
    if (seq === requestSeq) {
      errorText.value = err instanceof Error ? err.message : t('requestFailed')
    }
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

function clearFilters() {
  search.value = ''
  selectedDomain.value = ''
}

watch([search, selectedDomain], () => { void load(true) })
onMounted(() => { void load(true) })
</script>

<template>
  <div class="flex-1 flex flex-col min-h-0 p-3 space-y-2.5 text-xs">
    <div class="space-y-1.5">
      <div class="relative">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
        <DfInput v-model="search" :placeholder="t('agentCapabilitiesSearch')" class="pl-8 h-8 text-xs" />
      </div>
      <div class="flex items-center gap-1.5">
        <DfSelect v-model="selectedDomain" size="xs" class="flex-1">
          <option value="">{{ t('all') }}</option>
          <option v-for="opt in domainOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
        </DfSelect>
        <DfButton v-if="search || selectedDomain" size="xs" variant="ghost" @click="clearFilters">
          {{ t('clearSearch') }}
        </DfButton>
      </div>
    </div>

    <p v-if="errorText" class="text-[11px] text-[var(--danger)]">{{ errorText }}</p>

    <div class="flex-1 overflow-y-auto space-y-1.5">
      <p v-if="!loading && !capabilities.length" class="py-8 text-center text-[var(--text-muted)]">
        {{ discoveryHint || t('none') }}
      </p>
      <article
        v-for="cap in capabilities"
        :key="`${cap.name}:${cap.version}`"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 p-2.5 space-y-0.5"
      >
        <div class="flex items-center justify-between gap-1.5">
          <strong class="text-[11.5px] text-[var(--text-primary)] truncate">{{ cap.label || cap.name }}</strong>
          <span class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)] text-[9.5px] font-mono text-[var(--text-muted)] shrink-0">
            {{ cap.domain }}
          </span>
        </div>
        <p class="text-[10.5px] text-[var(--text-muted)] line-clamp-2">{{ cap.description }}</p>
      </article>

      <div v-if="hasMore" class="pt-1 text-center">
        <DfButton size="xs" variant="outline" :loading="loading" @click="load(false)">
          {{ t('loadMore') }}
        </DfButton>
      </div>
    </div>
  </div>
</template>

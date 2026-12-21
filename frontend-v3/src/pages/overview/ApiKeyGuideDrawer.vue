<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown, ChevronUp, ExternalLink, HelpCircle } from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'

const GUIDE_KEY = 'diceframe:onboarding:api-guide:v1'

const props = withDefaults(defineProps<{
  providerId?: string
  providerName?: string
  consoleUrl?: string
  isLocal?: boolean
  defaultOpen?: boolean
}>(), {
  providerId: 'deepseek',
  providerName: 'DeepSeek',
  consoleUrl: 'https://platform.deepseek.com/api_keys',
  isLocal: false,
  defaultOpen: false,
})

const { t } = useAppLocale()

function initialOpen(): boolean {
  try {
    const saved = localStorage.getItem(GUIDE_KEY)
    if (saved === 'collapsed') return false
    if (saved === 'expanded') return true
  } catch { /* ignore */ }
  return props.defaultOpen
}

const open = ref(initialOpen())

function toggle() {
  open.value = !open.value
  try {
    localStorage.setItem(GUIDE_KEY, open.value ? 'expanded' : 'collapsed')
  } catch { /* ignore */ }
}

const isDeepSeek = computed(() => props.providerId === 'deepseek')
const safeConsoleUrl = computed(() => (/^https?:\/\//i.test(props.consoleUrl || '') ? props.consoleUrl : 'https://platform.deepseek.com/api_keys'))
const consoleLabel = computed(() => (isDeepSeek.value ? t('apiGuideOpenDeepseek') : t('apiGuideOpenConsole', { provider: props.providerName || 'API' })))
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 overflow-hidden text-xs">
    <button
      type="button"
      class="w-full px-3.5 py-2.5 flex items-center justify-between gap-2 text-left text-[var(--accent-strong)] hover:bg-[var(--bg-hover)] transition-colors cursor-pointer"
      @click="toggle"
    >
      <span class="inline-flex items-center gap-1.5 font-semibold min-w-0">
        <HelpCircle class="h-3.5 w-3.5 shrink-0" />
        <span class="truncate">{{ isLocal ? t('apiGuideLocalTitle') : t('apiGuideTitle') }}</span>
      </span>
      <ChevronUp v-if="open" class="h-4 w-4 shrink-0 text-[var(--text-muted)]" />
      <ChevronDown v-else class="h-4 w-4 shrink-0 text-[var(--text-muted)]" />
    </button>

    <div v-if="open" class="px-3.5 pb-3.5 pt-1 space-y-2.5 border-t border-[var(--border-subtle)] text-[var(--text-secondary)] leading-relaxed">
      <template v-if="isLocal">
        <p>{{ t('apiGuideLocalHint') }}</p>
      </template>

      <template v-else>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('apiGuideDeepseekLead') }}</p>
          <a
            :href="safeConsoleUrl"
            target="_blank"
            rel="noopener noreferrer"
            class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold hover:brightness-110 shrink-0"
          >
            <span>{{ consoleLabel }}</span>
            <ExternalLink class="h-3 w-3" />
          </a>
        </div>

        <ol class="space-y-1.5 pl-4 list-decimal text-[11.5px] text-[var(--text-secondary)]">
          <li>{{ t('apiGuideStep1') }}</li>
          <li>{{ t('apiGuideStep2') }}</li>
          <li>{{ t('apiGuideStep3') }}</li>
          <li>{{ t('apiGuideStep4') }}</li>
        </ol>

        <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 px-3 py-2 text-[11px] text-[var(--text-muted)] space-y-0.5">
          <p><strong class="text-[var(--text-primary)]">{{ t('apiGuideTroubleTitle') }}</strong></p>
          <p>• {{ t('apiGuideTrouble401') }}</p>
          <p>• {{ t('apiGuideTrouble402') }}</p>
        </div>
      </template>
    </div>
  </div>
</template>

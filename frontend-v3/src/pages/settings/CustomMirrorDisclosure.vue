<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown, ChevronRight, Globe } from 'lucide-vue-next'
import DfInput from '@/components/ui/DfInput.vue'
import { useAppLocale } from '@/lib/i18n'

const model = defineModel<string | undefined>({ default: '' })
const { t } = useAppLocale()
const expanded = ref(false)
const configured = computed(() => Boolean(String(model.value || '').trim()))
</script>

<template>
  <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 overflow-hidden">
    <button
      type="button"
      class="w-full px-3 py-2 flex items-center justify-between gap-2 text-left text-xs hover:bg-[var(--bg-hover)]/60 transition-colors cursor-pointer"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <span class="inline-flex items-center gap-1.5 min-w-0">
        <Globe class="h-3.5 w-3.5 text-[var(--text-muted)] shrink-0" />
        <span class="font-medium text-[var(--text-secondary)] truncate">{{ t('customModelMirrorLabel') }}</span>
      </span>
      <span class="inline-flex items-center gap-1.5 shrink-0">
        <span
          v-if="configured"
          class="px-1.5 py-0.5 rounded-full bg-[var(--accent-soft)] text-[10px] font-medium text-[var(--accent-strong)]"
        >
          {{ t('custom') }}
        </span>
        <ChevronDown v-if="expanded" class="h-3.5 w-3.5 text-[var(--text-muted)]" />
        <ChevronRight v-else class="h-3.5 w-3.5 text-[var(--text-muted)]" />
      </span>
    </button>

    <div v-if="expanded" class="px-3 pb-3 pt-1.5 border-t border-[var(--border-subtle)] space-y-2">
      <DfInput
        v-model="model"
        type="url"
        :placeholder="t('customModelMirrorPlaceholder')"
      />
      <p class="text-[11px] leading-relaxed text-[var(--warning)]">
        {{ t('customModelMirrorWarning') }}
      </p>
    </div>
  </div>
</template>

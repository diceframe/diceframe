<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { AlertTriangle, FileCode2, RotateCcw, Save } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { systemApi } from '@/api/endpoints'
import type { SystemPromptTemplateItem } from '@/api/modules/system'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const { locale, t } = useAppLocale()
const toast = useToastStore()

const expanded = ref(false)
const loading = ref(false)
const saving = ref(false)
const templates = ref<SystemPromptTemplateItem[]>([])
const selectedFamily = ref('gm_system')
const selectedLang = ref(locale.value === 'zh-CN' ? 'zh' : locale.value)
const draft = ref('')
const showBuiltin = ref(false)

const families = computed(() => Array.from(new Set(templates.value.map(item => item.family))))
const langsForFamily = computed(() =>
  templates.value.filter(item => item.family === selectedFamily.value).map(item => item.lang),
)
const activeTemplate = computed<SystemPromptTemplateItem | null>(() =>
  templates.value.find(item => item.family === selectedFamily.value && item.lang === selectedLang.value)
  || templates.value.find(item => item.family === selectedFamily.value)
  || templates.value[0]
  || null,
)
const isDirty = computed(() => Boolean(activeTemplate.value && draft.value !== activeTemplate.value.effective_text))

function familyLabel(family: string): string {
  if (family === 'gm_system') return t('sysPromptFamilyGm')
  if (family === 'assistant_system') return t('sysPromptFamilyAssistant')
  if (family === 'check_planner') return t('sysPromptFamilyPlanner')
  return family
}

async function loadTemplates() {
  loading.value = true
  try {
    const res = await systemApi.listSystemPrompts()
    templates.value = res.templates || []
    if (activeTemplate.value) {
      selectedFamily.value = activeTemplate.value.family
      selectedLang.value = activeTemplate.value.lang
      draft.value = activeTemplate.value.effective_text
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

watch(activeTemplate, (tpl) => {
  if (tpl) draft.value = tpl.effective_text
})

async function saveOverride() {
  const tpl = activeTemplate.value
  if (!tpl || !draft.value.trim() || saving.value) return
  saving.value = true
  try {
    await systemApi.saveSystemPromptOverride(tpl.filename, draft.value)
    toast.success(t('sysPromptSaved'))
    await loadTemplates()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

async function resetOverride() {
  const tpl = activeTemplate.value
  if (!tpl || !tpl.is_overridden || saving.value) return
  const ok = await toast.confirm({
    title: t('sysPromptResetTitle'),
    content: t('sysPromptResetConfirm', { name: tpl.filename }),
    danger: true,
  })
  if (!ok) return
  saving.value = true
  try {
    await systemApi.resetSystemPromptOverride(tpl.filename)
    toast.success(t('sysPromptResetDone'))
    await loadTemplates()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

function toggleExpand() {
  expanded.value = !expanded.value
  if (expanded.value && !templates.value.length && !loading.value) {
    void loadTemplates()
  }
}

onMounted(() => {
  if (expanded.value) void loadTemplates()
})
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] overflow-hidden">
    <header class="px-4 py-3 flex flex-wrap items-center justify-between gap-3">
      <div class="flex items-center gap-2 min-w-0">
        <FileCode2 class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
        <div class="min-w-0">
          <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('sysPromptTitle') }}</h3>
          <p class="text-xs text-[var(--text-muted)]">{{ t('sysPromptSubtitle') }}</p>
        </div>
      </div>
      <DfButton size="xs" variant="outline" @click="toggleExpand">
        <span>{{ expanded ? t('collapse') : t('sysPromptManageAction') }}</span>
      </DfButton>
    </header>

    <div v-if="expanded" class="p-4 border-t border-[var(--border-subtle)] space-y-3.5 text-xs">
      <div class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_40%,transparent)] bg-[var(--warning-soft)]/55 px-3 py-2 flex items-start gap-2 text-[var(--warning)]">
        <AlertTriangle class="h-4 w-4 shrink-0 mt-0.5" />
        <span class="leading-relaxed">{{ t('sysPromptWarning') }}</span>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <div class="w-48">
            <DfSelect v-model="selectedFamily" size="sm" :aria-label="t('sysPromptFamilyLabel')">
              <option v-for="fam in families" :key="fam" :value="fam">{{ familyLabel(fam) }}</option>
            </DfSelect>
          </div>
          <div class="w-24">
            <DfSelect v-model="selectedLang" size="sm" :aria-label="t('language')">
              <option v-for="lg in langsForFamily" :key="lg" :value="lg">{{ lg }}</option>
            </DfSelect>
          </div>
          <span
            v-if="activeTemplate?.is_overridden"
            class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold text-[11px]"
          >
            {{ t('sysPromptOverriddenBadge') }}
          </span>
          <span
            v-else-if="activeTemplate"
            class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-muted)] text-[11px]"
          >
            {{ t('sysPromptBuiltinBadge') }}
          </span>
        </div>

        <div class="flex items-center gap-1.5">
          <DfButton size="xs" variant="ghost" @click="showBuiltin = !showBuiltin">
            <span>{{ showBuiltin ? t('sysPromptHideBuiltin') : t('sysPromptViewBuiltin') }}</span>
          </DfButton>
          <DfButton
            v-if="activeTemplate?.is_overridden"
            size="xs"
            variant="danger"
            :loading="saving"
            @click="resetOverride"
          >
            <RotateCcw class="h-3.5 w-3.5" />
            <span>{{ t('sysPromptResetBtn') }}</span>
          </DfButton>
          <DfButton
            size="xs"
            variant="primary"
            :loading="saving"
            :disabled="!activeTemplate || !draft.trim() || !isDirty"
            @click="saveOverride"
          >
            <Save class="h-3.5 w-3.5" />
            <span>{{ t('saveAction') }}</span>
          </DfButton>
        </div>
      </div>

      <div v-if="showBuiltin && activeTemplate" class="space-y-1">
        <span class="block text-[11px] font-semibold text-[var(--text-muted)]">{{ t('sysPromptBuiltinReference') }} ({{ activeTemplate.filename }})</span>
        <DfTextarea :model-value="activeTemplate.builtin_text" readonly :rows="8" class="font-mono text-[11.5px] opacity-85" />
      </div>

      <div v-if="activeTemplate" class="space-y-1">
        <div class="flex items-center justify-between text-[11px] text-[var(--text-muted)]">
          <span class="font-mono">{{ activeTemplate.filename }}</span>
          <span class="font-mono tabular-nums">{{ draft.length }} / 32000</span>
        </div>
        <DfTextarea
          v-model="draft"
          :rows="12"
          :aria-label="activeTemplate.filename"
          class="font-mono text-[12px] leading-relaxed"
        />
      </div>
    </div>
  </section>
</template>

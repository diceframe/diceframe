<script setup lang="ts">
import { ref } from 'vue'
import { CheckCircle2, FileText, Sparkles, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { catalogApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

defineProps<{ open: boolean }>()
const emit = defineEmits<{
  'update:open': [value: boolean]
  committed: []
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()

const busy = ref(false)
const fileName = ref('')
const draftJson = ref('')
const previewResult = ref<Record<string, unknown> | null>(null)

async function onFilePick(ev: Event) {
  const file = (ev.target as HTMLInputElement).files?.[0]
  if (!file) return
  fileName.value = file.name
  busy.value = true
  try {
    const form = new FormData()
    form.append('file', file)
    const res = await catalogApi.adventureScriptPreview(form, locale.value)
    previewResult.value = res
    draftJson.value = JSON.stringify(res.draft ?? res.adventure ?? res, null, 2)
    toast.success(t('advScriptUploadBtn'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
    ;(ev.target as HTMLInputElement).value = ''
  }
}

async function runReview() {
  if (!draftJson.value.trim() || busy.value) return
  busy.value = true
  try {
    const body = JSON.parse(draftJson.value) as Record<string, unknown>
    previewResult.value = await catalogApi.adventureScriptReview(body)
    toast.success(t('advScriptReviewBtn'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function runCommit() {
  if (!draftJson.value.trim() || busy.value) return
  busy.value = true
  try {
    const body = JSON.parse(draftJson.value) as Record<string, unknown>
    await catalogApi.adventureScriptCommit({
      ...body,
      reviewed: true,
      ...(previewResult.value?.plan_digest ? { plan_digest: previewResult.value.plan_digest } : {}),
    })
    toast.success(t('importSuccess'))
    emit('committed')
    emit('update:open', false)
    draftJson.value = ''
    previewResult.value = null
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <DfModal :open="open" :title="t('advScriptImportTitle')" size="xl" @update:open="emit('update:open', $event)">
    <div class="space-y-4">
      <p class="text-xs text-[var(--text-muted)]">{{ t('advScriptImportSubtitle') }}</p>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 text-xs text-[var(--text-secondary)]">
          <FileText class="h-4 w-4 text-[var(--accent-strong)]" />
          <span class="font-mono">{{ fileName || '—' }}</span>
        </div>
        <label class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)] cursor-pointer hover:brightness-110">
          <Upload class="h-3.5 w-3.5" />
          <span>{{ t('advScriptUploadBtn') }}</span>
          <input type="file" accept=".md,.txt,.docx,.pdf,.json" class="hidden" @change="onFilePick">
        </label>
      </div>

      <textarea
        v-model="draftJson"
        rows="10"
        class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs font-mono text-[var(--text-primary)]"
      />

      <pre v-if="previewResult" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-[11px] font-mono text-[var(--text-secondary)] overflow-auto max-h-44">{{ JSON.stringify(previewResult, null, 2) }}</pre>

      <div class="flex justify-end gap-2">
        <DfButton size="sm" variant="outline" :disabled="!draftJson.trim()" :loading="busy" @click="runReview">
          <Sparkles class="h-3.5 w-3.5" />
          <span>{{ t('advScriptReviewBtn') }}</span>
        </DfButton>
        <DfButton size="sm" variant="primary" :disabled="!draftJson.trim()" :loading="busy" @click="runCommit">
          <CheckCircle2 class="h-3.5 w-3.5" />
          <span>{{ t('advScriptCommitBtn') }}</span>
        </DfButton>
      </div>
    </div>
  </DfModal>
</template>

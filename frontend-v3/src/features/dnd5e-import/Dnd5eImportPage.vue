<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowLeft, CheckCircle2, FileJson, Sparkles, Upload } from 'lucide-vue-next'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { catalogApi, gamesApi } from '@/api/endpoints'
import { errorMessage, getCurrentGameKey } from '@/api/client'
import type { GameSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { buildGameOptions } from '@/features/play/gameOptions'
import { useToastStore } from '@/stores/useToastStore'

const router = useRouter()
const { locale, t } = useAppLocale()
const toast = useToastStore()

const games = ref<GameSummary[]>([])
const gameKey = ref(getCurrentGameKey() || '')
const actorJsonText = ref('')
const choicesJsonText = ref('{}')
const preview = ref<Record<string, unknown> | null>(null)
const parseError = ref('')
const busy = ref(false)

watch([actorJsonText, choicesJsonText, gameKey], () => {
  preview.value = null
  parseError.value = ''
})

const gameOptions = computed(() => buildGameOptions(games.value))

async function loadGames() {
  try {
    const res = await gamesApi.list()
    games.value = res.games || []
    if (!gameKey.value && games.value.length) gameKey.value = games.value[0].game_key
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function onFilePick(ev: Event) {
  const file = (ev.target as HTMLInputElement).files?.[0]
  if (!file) return
  actorJsonText.value = await file.text()
}

async function runPreview() {
  if (!gameKey.value || !actorJsonText.value.trim() || busy.value) return
  busy.value = true
  try {
    parseError.value = ''
    const actor = JSON.parse(actorJsonText.value)
    const selections = JSON.parse(choicesJsonText.value || '{}')
    preview.value = await catalogApi.dnd5eImportPreview(gameKey.value, {
      actor,
      selections,
      locale: locale.value,
    })
    toast.success(t('dnd5eImportPreviewBtn'))
  } catch (err) {
    parseError.value = errorMessage(err)
    toast.error(parseError.value)
  } finally {
    busy.value = false
  }
}

async function runCommit() {
  if (!gameKey.value || !preview.value || busy.value) return
  busy.value = true
  try {
    const actor = JSON.parse(actorJsonText.value)
    const selections = JSON.parse(choicesJsonText.value || '{}')
    await catalogApi.dnd5eImportCommit(gameKey.value, {
      actor,
      selections,
      locale: locale.value,
    })
    toast.success(t('importSuccess'))
    void router.push({ name: 'play', query: { game: gameKey.value } })
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

onMounted(() => void loadGames())
</script>

<template>
  <DfPageShell
    :title="t('dnd5eImportTitle')"
    :subtitle="t('dnd5eImportSubtitle')"
    eyebrow="FOUNDRY IMPORT"
  >
    <template #actions>
      <DfButton size="sm" variant="outline" @click="router.push('/characters')">
        <ArrowLeft class="h-3.5 w-3.5" />
        <span>{{ t('navCharacters') }}</span>
      </DfButton>
    </template>

    <div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
        <DfField for-id="dnd5e-import-game" :label="t('dnd5eImportSelectGame')" class="space-y-1.5">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="gameKey" :options="gameOptions" />
          </template>
        </DfField>

        <div class="flex items-center justify-between gap-2">
          <span class="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
            <FileJson class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('dnd5eImportUploadJson') }}</span>
          </span>
          <label class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs cursor-pointer hover:border-[var(--accent-border)]">
            <Upload class="h-3.5 w-3.5" />
            <span>.json</span>
            <input type="file" accept=".json" class="hidden" @change="onFilePick">
          </label>
        </div>

        <DfTextarea
          v-model="actorJsonText"
          :rows="10"
          :aria-label="t('dnd5eImportUploadJson')"
          placeholder="{ ... Foundry Actor JSON ... }"
          class="p-3 text-xs font-mono"
        />

        <DfField for-id="dnd5e-import-choices" :label="t('dnd5eChoicesPlaceholder')" class="space-y-1.5">
          <template #default="{ id }">
            <DfTextarea
              :id="id"
              v-model="choicesJsonText"
              :rows="3"
              class="p-2.5 text-xs font-mono"
            />
          </template>
        </DfField>

        <p v-if="parseError" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]">{{ parseError }}</p>
        <div class="flex flex-wrap gap-2">
          <DfButton size="sm" variant="outline" :loading="busy" @click="runPreview">
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('dnd5eImportPreviewBtn') }}</span>
          </DfButton>
          <DfButton size="sm" variant="primary" :disabled="!preview" :loading="busy" @click="runCommit">
            <CheckCircle2 class="h-3.5 w-3.5" />
            <span>{{ t('dnd5eImportCommitBtn') }}</span>
          </DfButton>
        </div>
      </section>

      <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3">
        <h2 class="text-xs font-semibold uppercase tracking-wider text-[var(--accent-strong)]">{{ t('dnd5eReportTitle') }}</h2>
        <details v-if="preview" open class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3">
          <summary class="text-xs font-medium text-[var(--accent-strong)] cursor-pointer">{{ t('viewRawJson') }}</summary>
          <pre class="mt-2 text-[11px] font-mono text-[var(--text-secondary)] overflow-auto max-h-[55vh]">{{ JSON.stringify(preview, null, 2) }}</pre>
        </details>
        <div v-else class="h-64 grid place-items-center text-xs text-[var(--text-muted)]">{{ t('noData') }}</div>
      </section>
    </div>
  </DfPageShell>
</template>

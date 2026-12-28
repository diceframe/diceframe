<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ArrowRight, CheckCircle2, FileText, Hammer, Package, Plus, RefreshCw, Trash2 } from 'lucide-vue-next'
import { RouterLink, useRouter } from 'vue-router'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import ContentTextReviewModal from '@/features/content-review/ContentTextReviewModal.vue'
import CreatorPackageExportDialog from './CreatorPackageExportDialog.vue'
import { useCreatorPageGuide } from './useCreatorPageGuide'
import {
  buildCreatorScaffold,
  CREATOR_SCAFFOLD_KINDS,
  type CreatorScaffoldKind,
} from './creatorTemplates'
import { catalogApi } from '@/api/endpoints'
import { errorMessage, peekApiCache } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const router = useRouter()
const { locale, t } = useAppLocale()
const toast = useToastStore()
useCreatorPageGuide()

const cachedProjects = peekApiCache<{ projects?: Array<Record<string, unknown>> }>('/creator/projects')
const projects = ref<Array<Record<string, unknown>>>(cachedProjects?.projects || [])
const loading = ref(!cachedProjects)
const loaded = ref(Boolean(cachedProjects))
const loadError = ref('')
const createOpen = ref(false)
const exportOpen = ref(false)
const reviewOpen = ref(false)
const quickPrompt = ref('')
const quickKind = ref<CreatorScaffoldKind>('adventure')
const title = ref('')
const kind = ref<CreatorScaffoldKind>('adventure')

function kindLabel(k: unknown): string {
  const s = String(k || 'adventure').toLowerCase()
  if (s === 'manuscript') return t('creatorScaffoldManuscript')
  if (s === 'rule' || s === 'ruleset') return t('creatorScaffoldRule')
  if (s === 'gameplay') return t('creatorScaffoldGameplay')
  if (s === 'toolkit' || s === 'tool') return t('creatorScaffoldToolkit')
  if (s === 'adventure') return t('creatorScaffoldAdventure')
  return t('creatorKindPack')
}
const description = ref('')
const saving = ref(false)
const busyId = ref('')

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const res = await catalogApi.creatorProjects()
    projects.value = res.projects || []
    loaded.value = true
  } catch (err) {
    loadError.value = errorMessage(err)
    toast.error(loadError.value)
  } finally {
    loading.value = false
  }
}

async function createFromHeroPrompt() {
  const promptText = quickPrompt.value.trim()
  if (!promptText) return
  saving.value = true
  try {
    const projectName = promptText.slice(0, 48)
    const res = await catalogApi.createCreatorProject({
      name: projectName,
      source: buildCreatorScaffold(quickKind.value, projectName, promptText, locale.value),
    })
    quickPrompt.value = ''
    toast.success(t('saved'))
    const createdId = String(res.project?.id || '')
    if (createdId) {
      await router.push({ name: 'creator-studio', params: { projectId: createdId }, query: { prompt: promptText } })
      return
    }
    await load()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

async function createProject() {
  if (!title.value.trim()) return
  saving.value = true
  try {
    const projectName = title.value.trim()
    await catalogApi.createCreatorProject({
      name: projectName,
      source: buildCreatorScaffold(kind.value, projectName, description.value.trim(), locale.value),
    })
    title.value = ''
    description.value = ''
    createOpen.value = false
    toast.success(t('saved'))
    await load()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

async function validateProject(id: string) {
  busyId.value = id
  try {
    const res = await catalogApi.validateCreatorProject(id)
    if (res.ok !== false && res.valid !== false) toast.success(res.message || t('testSucceeded'))
    else toast.error(res.message || t('testFailed'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyId.value = ''
  }
}

async function removeProject(id: string, name: string) {
  const ok = await toast.confirm({ title: t('delete'), content: name, danger: true })
  if (!ok) return
  try {
    await catalogApi.deleteCreatorProject(id)
    toast.success(t('deleted'))
    await load()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

onMounted(load)
</script>

<template>
  <DfPageShell eyebrow="CREATOR STUDIO" :title="t('creatorStudio')" :subtitle="`${t('contentLibrary')} · ${projects.length}`">
    <template #actions>
      <div data-guide-target="creator-actions" class="flex flex-wrap items-center gap-2.5">
        <DfButton size="sm" variant="outline" @click="exportOpen = true"><Package class="h-4 w-4" /><span>{{ t('creatorExportPackageBtn') }}</span></DfButton>
        <DfButton size="sm" variant="outline" @click="reviewOpen = true"><FileText class="h-4 w-4" /><span>{{ t('contentReviewTitle') }}</span></DfButton>
        <DfButton size="sm" :loading="loading" @click="load"><RefreshCw class="h-4 w-4" /><span>{{ t('refresh') }}</span></DfButton>
        <DfButton size="sm" variant="primary" @click="createOpen = true"><Plus class="h-4 w-4" /><span>{{ t('create') }}</span></DfButton>
      </div>
    </template>

    <!-- Hero Natural-Language Creator Bar with Unified Starter Goals -->
    <section data-guide-target="creator-hero" class="df-glass-panel rounded-2xl p-5 space-y-3">
      <div class="space-y-1">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs font-semibold text-[var(--text-primary)]">{{ t('creatorStarterGoalTitle') }}</span>
          <span class="text-[11px] text-[var(--text-muted)]">{{ t('creatorStarterGoalHint') }}</span>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 pt-1">
          <button
            v-for="opt in CREATOR_SCAFFOLD_KINDS"
            :key="opt"
            type="button"
            class="h-7 px-3 rounded-lg border text-xs transition-colors cursor-pointer"
            :class="quickKind === opt
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="quickKind = opt"
          >
            {{ kindLabel(opt) }}
          </button>
        </div>
      </div>
      <div class="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center">
        <DfInput v-model="quickPrompt" :placeholder="t('creatorPromptPlaceholder')" class="flex-1" @keydown.enter.prevent="createFromHeroPrompt" />
        <DfButton size="md" variant="primary" :loading="saving" :disabled="!quickPrompt.trim()" @click="createFromHeroPrompt">
          <Hammer class="h-4 w-4" /><span>{{ t('create') }}</span>
        </DfButton>
      </div>
    </section>

    <div data-guide-target="creator-projects">
      <DfLoadingState :loading="loading" :loaded="loaded" :error="loadError" variant="cards" :count="3" @retry="load">
      <div v-if="!projects.length" class="df-glass-panel rounded-2xl py-16 px-6 text-center space-y-2.5">
        <Hammer class="h-8 w-8 mx-auto text-[var(--accent-strong)]" />
        <p class="df-display text-lg font-bold text-[var(--text-primary)]">{{ t('creatorStudio') }}</p>
        <p class="text-xs text-[var(--text-muted)] max-w-md mx-auto leading-relaxed">{{ t('creatorEmptyHint') }}</p>
      </div>

      <div v-else class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        <article
          v-for="p in projects"
          :key="String(p.id || p.project_id)"
          class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4 hover:border-[var(--accent-border)] transition-colors"
        >
          <div class="space-y-1.5">
            <div class="flex items-center justify-between gap-2">
              <h3 class="df-display text-base font-bold text-[var(--text-primary)] truncate">{{ p.name || p.title || p.id }}</h3>
              <span class="px-2 py-0.5 rounded-md bg-[var(--accent-soft)] text-[10.5px] font-medium text-[var(--accent-strong)] shrink-0">{{ kindLabel(p.kind) }}</span>
            </div>
            <p class="text-xs text-[var(--text-secondary)] line-clamp-3">{{ p.description || t('noDescription') }}</p>
          </div>
          <div class="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-[var(--border-subtle)]">
            <div class="flex flex-wrap items-center gap-1.5">
              <RouterLink :to="{ name: 'creator-studio', params: { projectId: String(p.id || p.project_id) } }">
                <DfButton size="xs" variant="accent-soft">
                  <span>{{ t('openStudio') }}</span>
                  <ArrowRight class="h-3 w-3" />
                </DfButton>
              </RouterLink>
              <DfButton size="xs" variant="outline" :loading="busyId === String(p.id || p.project_id)" @click="validateProject(String(p.id || p.project_id))">
                <CheckCircle2 class="h-3.5 w-3.5 text-[var(--success)]" />
                <span>{{ t('creatorValidate') }}</span>
              </DfButton>
            </div>
            <DfButton size="icon" variant="danger" :title="`${t('delete')} ${p.name || p.title || p.id}`" :aria-label="`${t('delete')} ${p.name || p.title || p.id}`" @click="removeProject(String(p.id || p.project_id), String(p.name || p.title || p.id))">
              <Trash2 class="h-3.5 w-3.5" />
            </DfButton>
          </div>
        </article>
      </div>
    </DfLoadingState>
    </div>

    <DfModal :open="createOpen" :title="t('creatorStudio')" width="max-w-md" @close="createOpen = false">
      <div class="space-y-3">
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('worldName') }}</label>
          <DfInput v-model="title" />
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('creatorKindLabel') }}</label>
          <DfSelect v-model="kind" size="sm">
            <option v-for="opt in CREATOR_SCAFFOLD_KINDS" :key="opt" :value="opt">{{ kindLabel(opt) }}</option>
          </DfSelect>
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('description') }}</label>
          <textarea v-model="description" rows="3" class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 text-xs text-[var(--text-primary)] outline-none" />
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="createOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" :disabled="!title.trim()" @click="createProject">{{ t('create') }}</DfButton>
      </template>
    </DfModal>
    <CreatorPackageExportDialog :open="exportOpen" @close="exportOpen = false" />
    <ContentTextReviewModal v-model:open="reviewOpen" @committed="load" />
  </DfPageShell>
</template>

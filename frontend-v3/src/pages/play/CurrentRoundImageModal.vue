<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Image as ImageIcon, Sparkles } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { errorMessage } from '@/api/client'
import { playDeepApi, type JsonRecord } from '@/features/rulesets/api'
import type { GameDetail, LogEntry, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { stableRowKey } from '@/lib/stableKey'
import { useToastStore } from '@/stores/useToastStore'

interface StoryboardPanelDraft {
  participants: string[]
  location: string
  description: string
}

const props = defineProps<{
  open: boolean
  gameKey: string
  game: GameDetail | null
  log: LogEntry[]
  players: PlayerSeat[]
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  generated: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const prompt = ref('')
const targetRound = ref(0)
const panelCount = ref(0)
const panels = ref<StoryboardPanelDraft[]>([])
const candidatePanels = ref<StoryboardPanelDraft[] | null>(null)
const hasDraft = ref(false)
const useAvatarReferences = ref(false)
const combineAvatarReferences = ref(true)
const analyzing = ref(false)
const generating = ref(false)
const statusMsg = ref('')
const errorMsg = ref('')

const uploadAvatarCount = computed(() =>
  props.players.filter(p => p.character_sheet?.portrait?.kind === 'upload' && Boolean(p.character_sheet.portrait.asset_id)).length,
)

const panelCountNeedsAnalysis = computed(() =>
  panelCount.value >= 1 && (!hasDraft.value || panels.value.length !== panelCount.value),
)
const hasIncompletePanels = computed(() =>
  hasDraft.value && panels.value.some(p => !p.location.trim() || !p.description.trim()),
)
const generateDisabled = computed(() =>
  !prompt.value.trim() || panelCountNeedsAnalysis.value || hasIncompletePanels.value,
)

function normalizePanels(raw: unknown, fallbackLocation: string): StoryboardPanelDraft[] {
  if (!Array.isArray(raw)) return []
  return raw
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map(item => ({
      participants: Array.isArray(item.participants) ? item.participants.map(x => String(x || '').trim()).filter(Boolean) : [],
      location: String(item.location || fallbackLocation).trim(),
      description: String(item.description || '').trim(),
    }))
    .filter(item => item.location && item.description)
}

async function initModal() {
  const latest = [...props.log].reverse().find(item => String(item.gm_response || '').trim())
  targetRound.value = Number(latest?.round ?? Math.max(0, Number(props.game?.round_number || 1)))
  const scene = String(props.game?.scene || props.game?.world_name || '')
  const narration = String(latest?.gm_response || '').trim().slice(0, 1600)
  prompt.value = [scene, narration].filter(Boolean).join('\n')
  candidatePanels.value = null
  statusMsg.value = ''
  errorMsg.value = ''
  hasDraft.value = false
  panels.value = [{ participants: [], location: scene, description: narration || scene }]

  if (!props.gameKey) return
  try {
    const draft = await playDeepApi.storyboardDraft(props.gameKey)
    const saved = normalizePanels(draft?.panels, scene)
    if (saved.length) {
      panels.value = saved
      hasDraft.value = true
      statusMsg.value = t('storyboardDraftLoaded')
    }
    const cand = normalizePanels((draft?.candidate as JsonRecord | undefined)?.panels, scene)
    if (cand.length) {
      candidatePanels.value = cand
      statusMsg.value = t('storyboardCandidateReady')
    }
  } catch { /* fallback to narration prompt */ }
}

async function analyze() {
  if (!props.gameKey || analyzing.value) return
  analyzing.value = true
  errorMsg.value = ''
  statusMsg.value = t('storyboardAnalyzingHint')
  try {
    const res = await playDeepApi.analyzeStoryboard(props.gameKey, {
      round: targetRound.value,
      ...(panelCount.value > 0 ? { panel_count: panelCount.value } : {}),
    })
    const cand = normalizePanels(res.panels, String(props.game?.scene || ''))
    if (!cand.length) throw new Error(String(res.error || t('storyboardPanelRequired')))
    candidatePanels.value = cand
    statusMsg.value = t('storyboardCandidateReady')
  } catch (err) {
    statusMsg.value = ''
    errorMsg.value = errorMessage(err)
  } finally {
    analyzing.value = false
  }
}

function applyCandidate() {
  if (!candidatePanels.value?.length) return
  panels.value = candidatePanels.value.map(p => ({ ...p, participants: [...p.participants] }))
  hasDraft.value = true
  candidatePanels.value = null
  statusMsg.value = ''
}

function toggleParticipant(panel: StoryboardPanelDraft, uid: string, checked: boolean) {
  const next = new Set(panel.participants)
  if (checked) next.add(uid)
  else next.delete(uid)
  panel.participants = [...next]
}

async function generate() {
  if (!props.gameKey || !prompt.value.trim() || generating.value) return
  if (panelCountNeedsAnalysis.value) {
    errorMsg.value = t('storyboardCountNeedsAnalysis')
    return
  }
  const activePanels = hasDraft.value ? panels.value : []
  if (activePanels.some(p => !p.location.trim() || !p.description.trim())) {
    errorMsg.value = t('storyboardPanelRequired')
    return
  }
  generating.value = true
  errorMsg.value = ''
  try {
    await playDeepApi.generateCurrentRoundImage(props.gameKey, {
      prompt: prompt.value.trim(),
      round: targetRound.value,
      panels: activePanels,
      ...(panelCount.value > 0 ? { panel_count: panelCount.value } : {}),
      use_avatar_references: useAvatarReferences.value && uploadAvatarCount.value > 0,
      combine_avatar_references: combineAvatarReferences.value,
    })
    toast.success(t('generateRoundIllustration'))
    emit('generated')
    emit('update:open', false)
  } catch (err) {
    errorMsg.value = errorMessage(err)
  } finally {
    generating.value = false
  }
}

watch(() => props.open, (isOpen) => { if (isOpen) void initModal() })
</script>

<template>
  <DfModal :open="open" :title="t('generateRoundIllustration')" size="lg" @update:open="emit('update:open', $event)">
    <div class="space-y-4 max-h-[70vh] overflow-y-auto pr-1 text-xs">
      <DfField for-id="storyboard-prompt" class="space-y-1.5">
        <template #default="{ id }">
          <label :for="id" class="font-semibold text-[var(--text-secondary)]">{{ t('storyboardGallery') }}</label>
          <DfTextarea
            :id="id"
            v-model="prompt"
            :rows="5"
            class="bg-[var(--bg-surface-2)] p-3 text-xs"
          />
        </template>
      </DfField>

      <!-- Storyboard Controls -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="inline-flex items-center gap-2 text-[var(--text-secondary)] [&>div]:w-auto">
            <label for="storyboard-panel-count">{{ t('storyboardPanelCount') }}</label>
            <DfSelect
              id="storyboard-panel-count"
              size="xs"
              class="w-auto bg-[var(--bg-surface-1)] pl-2 pr-7"
              :model-value="panelCount"
              @update:model-value="panelCount = Number($event)"
            >
              <option :value="0">{{ t('storyboardAutomatic') }}</option>
              <option v-for="n in 6" :key="n" :value="n">{{ n }}</option>
            </DfSelect>
          </div>
          <div class="flex items-center gap-1.5">
            <DfButton size="xs" variant="outline" :loading="analyzing" @click="analyze">
              <Sparkles class="h-3.5 w-3.5" />
              <span>{{ hasDraft ? t('storyboardReanalyze') : t('storyboardAnalyze') }}</span>
            </DfButton>
            <DfButton v-if="candidatePanels" size="xs" variant="primary" @click="applyCandidate">
              {{ t('storyboardApplyCandidate') }}
            </DfButton>
          </div>
        </div>

        <p v-if="panelCountNeedsAnalysis" data-testid="storyboard-needs-analysis-hint" class="text-[11px] text-[var(--warning)] font-medium">{{ t('storyboardCountNeedsAnalysis') }}</p>
        <p v-else-if="statusMsg" class="text-[11px] text-[var(--accent-strong)]">{{ statusMsg }}</p>

        <!-- Candidate Preview -->
        <div v-if="candidatePanels" class="rounded-xl border border-dashed border-[var(--accent-border)] bg-[var(--accent-soft)]/25 p-3 space-y-2">
          <strong class="text-[var(--accent-strong)]">{{ t('storyboardCandidateTitle') }}</strong>
          <div v-for="(p, idx) in candidatePanels" :key="stableRowKey(p, 'cand')" class="border-t border-[var(--border-subtle)] pt-2 space-y-0.5">
            <strong class="text-[var(--text-primary)]">{{ t('storyboardPanelLabel', { index: idx + 1 }) }} · {{ p.location }}</strong>
            <p class="text-[var(--text-secondary)]">{{ p.description }}</p>
          </div>
        </div>

        <!-- Editable Applied Draft Panels -->
        <div v-if="hasDraft" class="space-y-2.5">
          <div v-for="(panel, idx) in panels" :key="stableRowKey(panel, 'panel')" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2">
            <strong class="text-[var(--accent-strong)]">{{ t('storyboardPanelLabel', { index: idx + 1 }) }}</strong>
            <DfInput
              v-model="panel.location"
              :aria-label="t('storyboardLocationPlaceholder')"
              :placeholder="t('storyboardLocationPlaceholder')"
              class="h-8 rounded-lg bg-[var(--bg-surface-2)] px-2.5 text-xs"
            />
            <div v-if="players.length" class="flex flex-wrap gap-2">
              <label v-for="pl in players" :key="pl.user_id" class="inline-flex items-center gap-1.5 text-[11px] text-[var(--text-secondary)] cursor-pointer">
                <DfSwitch
                  :model-value="panel.participants.includes(pl.user_id)"
                  :label="pl.character_name || pl.user_id"
                  @update:model-value="toggleParticipant(panel, pl.user_id, $event)"
                />
                <span>{{ pl.character_name || pl.user_id }}</span>
              </label>
            </div>
            <DfTextarea
              v-model="panel.description"
              :rows="2"
              :aria-label="t('description')"
              :placeholder="t('storyboardDescriptionPlaceholder')"
              class="rounded-lg bg-[var(--bg-surface-2)] p-2 text-xs"
            />
          </div>
        </div>
      </div>

      <!-- Avatar References -->
      <div class="space-y-1.5">
        <label class="inline-flex items-center gap-2 cursor-pointer" :class="uploadAvatarCount === 0 ? 'opacity-50 cursor-not-allowed' : ''">
          <DfSwitch
            :model-value="useAvatarReferences"
            :disabled="uploadAvatarCount === 0"
            :label="t('useAvatarReferences')"
            @update:model-value="useAvatarReferences = $event"
          />
          <span class="text-[var(--text-secondary)]">{{ t('useAvatarReferences') }} ({{ uploadAvatarCount }})</span>
        </label>
        <label v-if="useAvatarReferences && uploadAvatarCount > 0" class="flex items-center gap-2 pl-5 cursor-pointer">
          <DfSwitch
            :model-value="combineAvatarReferences"
            :label="t('combineAvatarReferences')"
            @update:model-value="combineAvatarReferences = $event"
          />
          <span class="text-[var(--text-muted)]">{{ t('combineAvatarReferences') }}</span>
        </label>
      </div>

      <p v-if="errorMsg" class="text-[var(--danger)]" role="alert">{{ errorMsg }}</p>
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('update:open', false)">{{ t('close') }}</DfButton>
      <DfButton variant="primary" :loading="generating" :disabled="generateDisabled" @click="generate">
        <ImageIcon class="h-3.5 w-3.5" />
        <span>{{ t('storyboardGenerateRound') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>

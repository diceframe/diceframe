<script setup lang="ts">
import { ref, watch } from 'vue'
import { Plus, Sparkles, Swords, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { catalogApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { stableRowKey } from '@/lib/stableKey'
import { useToastStore } from '@/stores/useToastStore'

interface ActDraft {
  title: string
  goal: string
  summary: string
}

interface EncounterDraft {
  name: string
  difficulty: string
  enemies: string
}

const props = defineProps<{
  open: boolean
  adventure: Record<string, unknown> | null
}>()

const emit = defineEmits<{
  close: []
  saved: []
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()

const tab = ref<'overview' | 'flow' | 'encounters' | 'json'>('overview')
const saving = ref(false)
const aiPrompt = ref('')
const aiBusy = ref(false)

const id = ref<string | undefined>(undefined)
const title = ref('')
const description = ref('')
const openingPrompt = ref('')
const acts = ref<ActDraft[]>([])
const encounters = ref<EncounterDraft[]>([])
const rawJson = ref('{}')

function parseActs(raw: unknown): ActDraft[] {
  if (!Array.isArray(raw)) return []
  return raw.map((item, idx) => {
    if (typeof item === 'string') return { title: `#${idx + 1}`, goal: '', summary: item }
    const rec = (item || {}) as Record<string, unknown>
    return {
      title: String(rec.title || rec.name || `#${idx + 1}`),
      goal: String(rec.goal || rec.objective || ''),
      summary: String(rec.summary || rec.description || rec.prompt || ''),
    }
  })
}

function parseEncounters(raw: unknown): EncounterDraft[] {
  if (!Array.isArray(raw)) return []
  return raw.map((item, idx) => {
    if (typeof item === 'string') return { name: `#${idx + 1}`, difficulty: 'standard', enemies: item }
    const rec = (item || {}) as Record<string, unknown>
    const enemies = Array.isArray(rec.enemies)
      ? rec.enemies.map(e => (typeof e === 'string' ? e : String((e as Record<string, unknown>).name || ''))).filter(Boolean).join(', ')
      : String(rec.enemies || rec.description || '')
    return {
      name: String(rec.name || rec.title || `#${idx + 1}`),
      difficulty: String(rec.difficulty || 'standard'),
      enemies,
    }
  })
}

function buildPayload(): Record<string, unknown> {
  const slug = `adv_${Date.now().toString(36)}`
  return {
    ...(!id.value ? { directory_id: slug, world_policy: 'portable' } : {}),
    name: title.value.trim(),
    summary: description.value.trim(),
    description: description.value.trim(),
    opening_prompt: openingPrompt.value.trim(),
    ...(acts.value.length ? { acts: acts.value.map((a, i) => ({ id: `act_${i + 1}`, title: a.title, goal: a.goal, summary: a.summary })) } : {}),
    ...(encounters.value.length ? { encounters: encounters.value.map((e, i) => ({ id: `enc_${i + 1}`, name: e.name, difficulty: e.difficulty, description: e.enemies })) } : {}),
    language: locale.value,
  }
}

watch(() => [props.open, props.adventure] as const, ([isOpen, adv]) => {
  if (!isOpen) return
  tab.value = 'overview'
  id.value = adv ? String(adv.id || adv.adventure_id || '') || undefined : undefined
  title.value = String(adv?.title || adv?.name || '')
  description.value = String(adv?.description || adv?.summary || '')
  openingPrompt.value = String(adv?.opening_prompt || '')
  acts.value = parseActs(adv?.acts)
  encounters.value = parseEncounters(adv?.encounters)
  rawJson.value = JSON.stringify(adv || {}, null, 2)
}, { immediate: true })

function switchTab(next: 'overview' | 'flow' | 'encounters' | 'json') {
  if (next === 'json') rawJson.value = JSON.stringify(buildPayload(), null, 2)
  tab.value = next
}

async function aiDraftAdventure() {
  if (!aiPrompt.value.trim()) return
  aiBusy.value = true
  try {
    const res = await catalogApi.aiDraftAdventure(aiPrompt.value.trim(), locale.value)
    let d: Record<string, unknown> = res.adventure || {}
    if (!Object.keys(d).length && (res.text || res.content)) {
      const raw = String(res.text || res.content || '')
      const jsonMatch = raw.match(/\{[\s\S]*\}/)
      if (jsonMatch) {
        try { d = JSON.parse(jsonMatch[0]) as Record<string, unknown> } catch { d = { description: raw } }
      } else d = { description: raw }
    }
    if (d.title || d.name) title.value = String(d.title || d.name)
    if (d.description || d.summary) description.value = String(d.description || d.summary)
    if (d.opening_prompt) openingPrompt.value = String(d.opening_prompt)
    if (Array.isArray(d.acts)) acts.value = parseActs(d.acts)
    if (Array.isArray(d.encounters)) encounters.value = parseEncounters(d.encounters)
    rawJson.value = JSON.stringify(d, null, 2)
    toast.success(t('createAdventure'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    aiBusy.value = false
  }
}

async function save() {
  if (!title.value.trim() && tab.value !== 'json') return
  saving.value = true
  try {
    const payload = tab.value === 'json'
      ? (JSON.parse(rawJson.value || '{}') as Record<string, unknown>)
      : buildPayload()
    if (id.value) await catalogApi.updateAdventure(id.value, payload)
    else await catalogApi.createAdventure(payload)
    toast.success(t('settingsSaved'))
    emit('saved')
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

function tabLabel(tb: 'overview' | 'flow' | 'encounters' | 'json'): string {
  if (tb === 'overview') return t('advTabOverview')
  if (tb === 'flow') return t('advTabFlow')
  if (tb === 'encounters') return t('advTabEncounters')
  return t('advTabJson')
}
</script>

<template>
  <DfModal :open="open" :title="t('createAdventure')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-3.5 text-xs">
      <div class="flex gap-2">
        <DfInput v-model="aiPrompt" :placeholder="t('openingPromptPlaceholder')" class="flex-1" />
        <DfButton size="sm" variant="accent-soft" :loading="aiBusy" :disabled="!aiPrompt.trim()" @click="aiDraftAdventure">
          <Sparkles class="h-3.5 w-3.5" /><span>{{ t('advAiDraft') }}</span>
        </DfButton>
      </div>

      <div class="grid grid-cols-4 gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 text-[11px]">
        <button
          v-for="tb in (['overview', 'flow', 'encounters', 'json'] as const)"
          :key="tb"
          type="button"
          class="h-7 rounded-lg cursor-pointer"
          :class="tab === tb ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
          @click="switchTab(tb)"
        >
          {{ tabLabel(tb) }}
        </button>
      </div>

      <!-- TAB 1: Overview -->
      <template v-if="tab === 'overview'">
        <div class="space-y-1"><label class="text-[var(--text-secondary)] font-medium">{{ t('worldName') }}</label><DfInput v-model="title" /></div>
        <div class="space-y-1"><label class="text-[var(--text-secondary)] font-medium">{{ t('description') }}</label><textarea v-model="description" rows="2" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" /></div>
        <div class="space-y-1"><label class="text-[var(--text-secondary)] font-medium">{{ t('openingPrompt') }}</label><textarea v-model="openingPrompt" rows="3" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" /></div>
      </template>

      <!-- TAB 2: Visual Acts / Flow Cards -->
      <div v-else-if="tab === 'flow'" class="space-y-2.5">
        <div class="flex items-center justify-between">
          <strong class="text-[var(--text-primary)]">{{ t('advTabFlow') }} ({{ acts.length }})</strong>
          <DfButton size="xs" variant="outline" @click="acts.push({ title: '', goal: '', summary: '' })">
            <Plus class="h-3.5 w-3.5" /><span>{{ t('add') }}</span>
          </DfButton>
        </div>
        <p v-if="!acts.length" class="rounded-xl border border-dashed border-[var(--border-default)] py-8 text-center text-[var(--text-muted)]">{{ t('noResults') }}</p>
        <div v-else class="space-y-2 max-h-72 overflow-y-auto pr-1">
          <div v-for="(act, idx) in acts" :key="stableRowKey(act, 'act')" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3 space-y-2">
            <div class="flex items-center gap-2">
              <span class="px-2 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-mono text-[10.5px]">#{{ idx + 1 }}</span>
              <DfInput v-model="act.title" :placeholder="t('worldName')" class="flex-1" />
              <DfInput v-model="act.goal" :placeholder="t('advActGoalPlaceholder')" class="flex-1" />
              <button type="button" class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="acts.splice(idx, 1)">
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
            <textarea v-model="act.summary" rows="2" :placeholder="t('description')" class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 outline-none" />
          </div>
        </div>
      </div>

      <!-- TAB 3: Visual Encounters Cards -->
      <div v-else-if="tab === 'encounters'" class="space-y-2.5">
        <div class="flex items-center justify-between">
          <strong class="text-[var(--text-primary)] inline-flex items-center gap-1.5"><Swords class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('advTabEncounters') }} ({{ encounters.length }})</strong>
          <DfButton size="xs" variant="outline" @click="encounters.push({ name: '', difficulty: 'standard', enemies: '' })">
            <Plus class="h-3.5 w-3.5" /><span>{{ t('add') }}</span>
          </DfButton>
        </div>
        <p v-if="!encounters.length" class="rounded-xl border border-dashed border-[var(--border-default)] py-8 text-center text-[var(--text-muted)]">{{ t('noResults') }}</p>
        <div v-else class="space-y-2 max-h-72 overflow-y-auto pr-1">
          <div v-for="(enc, idx) in encounters" :key="stableRowKey(enc, 'enc')" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3 space-y-2">
            <div class="flex items-center gap-2">
              <DfInput v-model="enc.name" :placeholder="t('worldName')" class="flex-1" />
              <DfInput v-model="enc.difficulty" placeholder="standard / lethal" class="w-32" />
              <button type="button" class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="encounters.splice(idx, 1)">
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
            <textarea v-model="enc.enemies" rows="2" :placeholder="t('advEncountersPlaceholder')" class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 outline-none" />
          </div>
        </div>
      </div>

      <!-- TAB 4: Expert JSON -->
      <textarea v-else v-model="rawJson" rows="10" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono outline-none" />
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="saving" @click="save">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>
</template>

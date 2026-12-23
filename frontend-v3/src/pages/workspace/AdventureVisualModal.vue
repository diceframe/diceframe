<script setup lang="ts">
import { ref, watch } from 'vue'
import { Plus, Sparkles, Swords, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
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
const packageFiles = ref<Record<string, unknown> | null>(null)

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

function buildUpdateFilesPayload(): Record<string, unknown> {
  const baseFiles = packageFiles.value
    ? (JSON.parse(JSON.stringify(packageFiles.value)) as Record<string, unknown>)
    : {}
  const advJson = (baseFiles['adventure.json'] && typeof baseFiles['adventure.json'] === 'object'
    ? (baseFiles['adventure.json'] as Record<string, unknown>)
    : {})
  if (title.value.trim()) advJson.name = title.value.trim()
  advJson.summary = description.value.trim()
  if (openingPrompt.value.trim()) advJson.opening_prompt = openingPrompt.value.trim()
  if (acts.value.length) advJson.acts = acts.value.map((a, i) => ({ id: `act_${i + 1}`, title: a.title, goal: a.goal, summary: a.summary }))
  if (encounters.value.length) advJson.encounters = encounters.value.map((e, i) => ({ id: `enc_${i + 1}`, name: e.name, difficulty: e.difficulty, description: e.enemies }))
  baseFiles['adventure.json'] = advJson
  for (const [pathKey, val] of Object.entries(baseFiles)) {
    if (!pathKey.startsWith('locales/') || !val || typeof val !== 'object') continue
    const rec = val as Record<string, unknown>
    const target = rec.target as Record<string, unknown> | undefined
    if (target?.kind === 'adventure') {
      const fields = (rec.fields && typeof rec.fields === 'object' ? rec.fields : {}) as Record<string, unknown>
      if (title.value.trim()) fields.name = title.value.trim()
      fields.summary = description.value.trim()
      rec.fields = fields
    }
  }
  return { files: baseFiles, language: locale.value }
}

watch(() => [props.open, props.adventure] as const, async ([isOpen, adv]) => {
  if (!isOpen) return
  tab.value = 'overview'
  const advId = adv ? String(adv.adventure_id || adv.id || '') || undefined : undefined
  id.value = advId
  packageFiles.value = null
  title.value = String(adv?.title || adv?.name || '')
  description.value = String(adv?.description || adv?.summary || '')
  openingPrompt.value = String(adv?.opening_prompt || '')
  acts.value = parseActs(adv?.acts)
  encounters.value = parseEncounters(adv?.encounters)
  rawJson.value = JSON.stringify(adv || {}, null, 2)
  if (advId) {
    try {
      const detail = await catalogApi.adventureDetail(advId, locale.value)
      const pkg = detail.adventure
      if (pkg && typeof pkg.files === 'object' && pkg.files) {
        packageFiles.value = pkg.files as Record<string, unknown>
        const advJson = (packageFiles.value['adventure.json'] || {}) as Record<string, unknown>
        if (advJson.name) title.value = String(advJson.name)
        if (advJson.summary !== undefined) description.value = String(advJson.summary || '')
        if (advJson.opening_prompt !== undefined) openingPrompt.value = String(advJson.opening_prompt || '')
        if (Array.isArray(advJson.acts)) acts.value = parseActs(advJson.acts)
        if (Array.isArray(advJson.encounters)) encounters.value = parseEncounters(advJson.encounters)
        rawJson.value = JSON.stringify({ files: packageFiles.value, language: locale.value }, null, 2)
      }
    } catch { /* fallback to summary fields */ }
  }
}, { immediate: true })

function switchTab(next: 'overview' | 'flow' | 'encounters' | 'json') {
  if (next === 'json') {
    rawJson.value = JSON.stringify(id.value && packageFiles.value ? buildUpdateFilesPayload() : buildPayload(), null, 2)
  }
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
      : (id.value && packageFiles.value ? buildUpdateFilesPayload() : buildPayload())
    if (id.value) await catalogApi.updateAdventure(id.value, payload)
    else await catalogApi.createAdventure(payload)
    toast.success(t('saved'))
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
        <DfField for-id="adv-visual-title" :label="t('worldName')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="title" />
          </template>
        </DfField>
        <DfField for-id="adv-visual-description" :label="t('description')" class="space-y-1">
          <template #default="{ id }">
            <DfTextarea :id="id" v-model="description" rows="2" class="p-2.5 text-xs" />
          </template>
        </DfField>
        <DfField for-id="adv-visual-opening-prompt" :label="t('openingPrompt')" class="space-y-1">
          <template #default="{ id }">
            <DfTextarea :id="id" v-model="openingPrompt" rows="3" class="p-2.5 text-xs" />
          </template>
        </DfField>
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
              <button type="button" class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="acts.splice(idx, 1)" :aria-label="t('advRemoveAct')">
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
            <DfField :for-id="`adv-act-summary-${idx}`" class="flex-1">
              <template #default="{ id }">
                <DfTextarea
                  :id="id"
                  v-model="act.summary"
                  rows="2"
                  :placeholder="t('description')"
                  :aria-label="t('description')"
                  class="rounded-lg bg-[var(--bg-surface-1)] p-2 text-xs"
                />
              </template>
            </DfField>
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
              <button type="button" class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="encounters.splice(idx, 1)" :aria-label="t('advRemoveEncounter')">
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
            <DfField :for-id="`adv-enc-enemies-${idx}`" class="flex-1">
              <template #default="{ id }">
                <DfTextarea
                  :id="id"
                  v-model="enc.enemies"
                  rows="2"
                  :placeholder="t('advEncountersPlaceholder')"
                  :aria-label="t('advEncountersPlaceholder')"
                  class="rounded-lg bg-[var(--bg-surface-1)] p-2 text-xs"
                />
              </template>
            </DfField>
          </div>
        </div>
      </div>

      <!-- TAB 4: Expert JSON -->
      <DfTextarea v-else v-model="rawJson" rows="10" :aria-label="t('advTabJson')" class="p-3 font-mono text-xs" />
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="saving" @click="save">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>
</template>

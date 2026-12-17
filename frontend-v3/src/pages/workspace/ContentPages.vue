<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { ArrowRight, BookOpen, Compass, Copy, Download, Edit3, Globe, Hammer, Package, Play, Plus, RefreshCw, ScrollText, Search, Shield, Sparkles, Trash2, Upload, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import AdventureScriptImportModal from '@/features/adventures/AdventureScriptImportModal.vue'
import { catalogApi, lorebookApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import type { LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleDescription, resolveRuleTitle } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{ mode: 'library' | 'worlds' | 'rules' | 'adventures' | 'modules' }>()
const router = useRouter()
const { locale, t } = useAppLocale()
const { resolveCoverUrl } = useThemeState()
const toast = useToastStore()

const worlds = ref<WorldSummary[]>([])
const rules = ref<RuleSummary[]>([])
const gameplays = ref<Array<Record<string, unknown>>>([])
const adventures = ref<Array<Record<string, unknown>>>([])
const modules = ref<Array<Record<string, unknown>>>([])
const lorebooks = ref<LorebookCard[]>([])
const loading = ref(false)
const saving = ref(false)

// Shared search/filter controls
const search = ref('')
const langFilter = ref('')
const libraryTab = ref<'all' | 'adventures' | 'worlds' | 'lorebooks' | 'modules'>('all')
const rulesSubTab = ref<'rules' | 'gameplays'>('rules')

// World Definition CRUD Modal
const worldModalOpen = ref(false)
const worldDraft = ref<{ id?: string; name: string; description: string; starter_scene: string; gm_style: string }>({
  name: '',
  description: '',
  starter_scene: '',
  gm_style: '',
})

// Adventures 4-tab Structured Editor + AI Draft + Import
const advModalOpen = ref(false)
const advScriptImportOpen = ref(false)
const advEditTab = ref<'overview' | 'flow' | 'encounters' | 'json'>('overview')
const advDraft = ref<{ id?: string; title: string; description: string; opening_prompt: string; acts: string; encounters: string; rawJson: string }>({
  title: '',
  description: '',
  opening_prompt: '',
  acts: '',
  encounters: '',
  rawJson: '{}',
})
const advAiPrompt = ref('')
const advAiBusy = ref(false)
const advImportInput = ref<HTMLInputElement | null>(null)

// Modules Import
const modImportInput = ref<HTMLInputElement | null>(null)

// Visual Rule Template Editor with JSON Sync
const ruleModalOpen = ref(false)
const ruleJsonMode = ref(false)
const ruleDraft = ref<{
  id?: string
  source_rule_id: string
  name: string
  description: string
  gm_title: string
  dice_mechanic: string
  currency_name: string
  attributes_csv: string
  system_prompt: string
  rawJson: string
}>({
  source_rule_id: '',
  name: '',
  description: '',
  gm_title: 'GM',
  dice_mechanic: '1d20',
  currency_name: 'Gold',
  attributes_csv: 'STR, DEX, CON, INT, WIS, CHA',
  system_prompt: '',
  rawJson: '{}',
})

const filteredWorlds = computed(() => {
  const q = search.value.trim().toLowerCase()
  return worlds.value.filter(w => {
    if (langFilter.value && String(w.language || '') !== langFilter.value) return false
    if (!q) return true
    return `${w.name || ''} ${w.world_name || ''} ${w.description || ''}`.toLowerCase().includes(q)
  })
})

const filteredRules = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return rules.value
  return rules.value.filter(r =>
    `${resolveRuleTitle(r, locale.value)} ${r.rule_id} ${resolveRuleDescription(r, locale.value)}`.toLowerCase().includes(q),
  )
})

function libraryTabLabel(tab: 'all' | 'adventures' | 'worlds' | 'lorebooks' | 'modules'): string {
  if (tab === 'adventures') return t('contentTabAdventures')
  if (tab === 'worlds') return t('contentTabWorlds')
  if (tab === 'lorebooks') return t('contentTabLorebooks')
  if (tab === 'modules') return t('contentTabModules')
  return t('all')
}

function advTabLabel(tab: 'overview' | 'flow' | 'encounters' | 'json'): string {
  if (tab === 'overview') return t('advTabOverview')
  if (tab === 'flow') return t('advTabFlow')
  if (tab === 'encounters') return t('advTabEncounters')
  return t('advTabJson')
}

const filteredAdventures = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return adventures.value
  return adventures.value.filter(a => `${a.title || ''} ${a.name || ''} ${a.description || ''}`.toLowerCase().includes(q))
})

const filteredModules = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return modules.value
  return modules.value.filter(m => `${m.name || ''} ${m.title || ''} ${m.description || ''}`.toLowerCase().includes(q))
})

async function load() {
  loading.value = true
  try {
    const m = props.mode
    const needWorlds = m === 'library' || m === 'worlds'
    const needRules = m === 'rules'
    const needAdv = m === 'library' || m === 'adventures'
    const needMod = m === 'library' || m === 'modules'
    const needLb = m === 'library'
    const [wTpl, wCustom, r, g, a, mod, lb] = await Promise.allSettled([
      needWorlds ? catalogApi.worlds() : Promise.resolve(null),
      needWorlds ? lorebookApi.worlds() : Promise.resolve(null),
      needRules ? catalogApi.rules() : Promise.resolve(null),
      needRules ? catalogApi.gameplays() : Promise.resolve(null),
      needAdv ? catalogApi.adventures() : Promise.resolve(null),
      needMod ? catalogApi.modules() : Promise.resolve(null),
      needLb ? lorebookApi.books(undefined, true) : Promise.resolve(null),
    ])
    if (needWorlds) {
      const mergedWorlds = new Map<string, WorldSummary>()
      if (wTpl.status === 'fulfilled' && wTpl.value) {
        for (const item of wTpl.value.templates || wTpl.value.worlds || []) {
          const k = String(item.id || item.world_id || '')
          if (k) mergedWorlds.set(k, item)
        }
      }
      if (wCustom.status === 'fulfilled' && wCustom.value) {
        for (const item of wCustom.value.worlds || wCustom.value.templates || []) {
          const k = String(item.id || item.world_id || '')
          if (k && !mergedWorlds.has(k)) mergedWorlds.set(k, item)
        }
      }
      worlds.value = Array.from(mergedWorlds.values())
    }
    if (r.status === 'fulfilled' && r.value) rules.value = r.value.rules || []
    if (g.status === 'fulfilled' && g.value) gameplays.value = g.value.gameplays || []
    if (a.status === 'fulfilled' && a.value) adventures.value = a.value.adventures || []
    if (mod.status === 'fulfilled' && mod.value) modules.value = mod.value.modules || []
    if (lb.status === 'fulfilled' && lb.value) lorebooks.value = lb.value.books || lb.value.lorebooks || []
  } finally {
    loading.value = false
  }
}

// World CRUD
function openWorldModal(w?: WorldSummary) {
  const rec = (w || {}) as Record<string, unknown>
  worldDraft.value = {
    id: w ? String(w.id || w.world_id || '') : undefined,
    name: String(w?.name || w?.world_name || ''),
    description: String(w?.description || rec.world_setting || ''),
    starter_scene: String(rec.starter_scene || ''),
    gm_style: String(rec.gm_style || ''),
  }
  worldModalOpen.value = true
}

async function saveWorld() {
  if (!worldDraft.value.name.trim()) return
  saving.value = true
  try {
    const payload = {
      name: worldDraft.value.name.trim(),
      description: worldDraft.value.description.trim(),
      world_setting: worldDraft.value.description.trim(),
      starter_scene: worldDraft.value.starter_scene.trim() || undefined,
      gm_style: worldDraft.value.gm_style.trim() || undefined,
    }
    if (worldDraft.value.id) await lorebookApi.updateWorld(worldDraft.value.id, payload)
    else await lorebookApi.createWorld(payload)
    worldModalOpen.value = false
    toast.success(t('settingsSaved'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}

async function cloneWorld(id: string) {
  try { await lorebookApi.cloneWorld(id); toast.success(t('settingsSaved')); await load() } catch (err) { toast.error(errorMessage(err)) }
}
async function deleteWorld(id: string, name: string) {
  if (!(await toast.confirm({ title: t('delete'), content: name, danger: true }))) return
  try { await lorebookApi.deleteWorld(id); toast.success(t('deleted')); await load() } catch (err) { toast.error(errorMessage(err)) }
}

// Adventures Structured Editor
function openAdvModal(adv?: Record<string, unknown>) {
  advEditTab.value = 'overview'
  advDraft.value = {
    id: adv ? String(adv.id || adv.adventure_id || '') : undefined,
    title: String(adv?.title || adv?.name || ''),
    description: String(adv?.description || adv?.summary || ''),
    opening_prompt: String(adv?.opening_prompt || ''),
    acts: Array.isArray(adv?.acts) ? JSON.stringify(adv.acts, null, 2) : String(adv?.acts || ''),
    encounters: Array.isArray(adv?.encounters) ? JSON.stringify(adv.encounters, null, 2) : String(adv?.encounters || ''),
    rawJson: JSON.stringify(adv || {}, null, 2),
  }
  advModalOpen.value = true
}

async function aiDraftAdventure() {
  if (!advAiPrompt.value.trim()) return
  advAiBusy.value = true
  try {
    const res = await catalogApi.aiDraftAdventure(advAiPrompt.value.trim(), locale.value)
    let d: Record<string, unknown> = res.adventure || {}
    if (!Object.keys(d).length && (res.text || res.content)) {
      const raw = String(res.text || res.content || '')
      const jsonMatch = raw.match(/\{[\s\S]*\}/)
      if (jsonMatch) {
        try { d = JSON.parse(jsonMatch[0]) as Record<string, unknown> } catch { d = { description: raw } }
      } else {
        d = { description: raw }
      }
    }
    if (d.title || d.name) advDraft.value.title = String(d.title || d.name)
    if (d.description || d.summary) advDraft.value.description = String(d.description || d.summary)
    if (d.opening_prompt) advDraft.value.opening_prompt = String(d.opening_prompt)
    advDraft.value.rawJson = JSON.stringify(d, null, 2)
    toast.success(t('createAdventure'))
  } catch (err) { toast.error(errorMessage(err)) } finally { advAiBusy.value = false }
}

function tryParseJsonField(raw: string): unknown {
  const s = raw.trim()
  if (!s) return undefined
  try { return JSON.parse(s) } catch { return s }
}

async function saveAdventure() {
  if (!advDraft.value.title.trim() && advEditTab.value !== 'json') return
  saving.value = true
  try {
    const slug = `adv_${Date.now().toString(36)}`
    const actsParsed = tryParseJsonField(advDraft.value.acts)
    const encParsed = tryParseJsonField(advDraft.value.encounters)
    const payload = advEditTab.value === 'json'
      ? (JSON.parse(advDraft.value.rawJson || '{}') as Record<string, unknown>)
      : {
          ...(!advDraft.value.id ? { directory_id: slug, world_policy: 'portable' } : {}),
          name: advDraft.value.title.trim(),
          summary: advDraft.value.description.trim(),
          description: advDraft.value.description.trim(),
          opening_prompt: advDraft.value.opening_prompt.trim(),
          ...(actsParsed !== undefined ? { acts: actsParsed } : {}),
          ...(encParsed !== undefined ? { encounters: encParsed } : {}),
          language: locale.value,
        }
    if (advDraft.value.id) await catalogApi.updateAdventure(advDraft.value.id, payload)
    else await catalogApi.createAdventure(payload)
    advModalOpen.value = false
    toast.success(t('settingsSaved'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}

async function copyAdv(id: string) {
  try {
    await catalogApi.copyAdventure(id)
    toast.success(t('settingsSaved'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) }
}

async function exportAdv(id: string, name: string) {
  try {
    const res = await catalogApi.exportAdventure(id)
    await downloadResponse(res, `${name || id}.dfadventure.zip`)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function deleteAdv(id: string, name: string) {
  const ok = await toast.confirm({ title: t('delete'), content: name, danger: true })
  if (!ok) return
  try {
    await catalogApi.deleteAdventure(id)
    toast.success(t('deleted'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleImportAdventure(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  try {
    const form = new FormData()
    form.append('file', file)
    await catalogApi.importAdventure(form)
    toast.success(t('importSuccess'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) } finally { ;(e.target as HTMLInputElement).value = '' }
}

async function handleImportModule(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  try {
    const form = new FormData()
    form.append('file', file)
    await catalogApi.importModule(form)
    toast.success(t('importSuccess'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) } finally { ;(e.target as HTMLInputElement).value = '' }
}

function formatRuleAttrs(raw: unknown): string {
  if (!Array.isArray(raw)) return 'STR, DEX, CON, INT, WIS, CHA'
  return raw.map(a => (typeof a === 'string' ? a : String((a as Record<string, unknown>)?.key || (a as Record<string, unknown>)?.id || (a as Record<string, unknown>)?.name || ''))).filter(Boolean).join(', ')
}

function openRuleModal(r?: RuleSummary) {
  ruleJsonMode.value = false
  const rec = (r || {}) as Record<string, unknown>
  ruleDraft.value = {
    id: r?.rule_id,
    source_rule_id: String(rec.source_rule_id || r?.rule_id || rules.value[0]?.rule_id || ''),
    name: r ? resolveRuleTitle(r, locale.value) : '',
    description: r ? resolveRuleDescription(r, locale.value) : '',
    gm_title: String(r?.gm_title || 'GM'),
    dice_mechanic: String(r?.dice || r?.mechanics || rec.dice_mechanic || '1d20'),
    currency_name: String(r?.currency_name || rec.currency_name || t('currencyGold')),
    attributes_csv: formatRuleAttrs(rec.attributes),
    system_prompt: String(rec.system_prompt || ''),
    rawJson: JSON.stringify(r || {}, null, 2),
  }
  ruleModalOpen.value = true
}

function toggleRuleJsonMode() {
  if (!ruleJsonMode.value) {
    ruleDraft.value.rawJson = JSON.stringify({
      source_rule_id: ruleDraft.value.source_rule_id || rules.value[0]?.rule_id || '',
      rule_name: ruleDraft.value.name,
      name: ruleDraft.value.name,
      display_name: ruleDraft.value.name,
      description: ruleDraft.value.description,
      gm_title: ruleDraft.value.gm_title,
      dice_mechanic: ruleDraft.value.dice_mechanic,
      currency_name: ruleDraft.value.currency_name,
      attributes: ruleDraft.value.attributes_csv.split(/[,，]/).map(s => s.trim()).filter(Boolean),
      system_prompt: ruleDraft.value.system_prompt,
    }, null, 2)
  } else {
    try {
      const parsed = JSON.parse(ruleDraft.value.rawJson || '{}') as Record<string, unknown>
      if (parsed.name || parsed.rule_name) ruleDraft.value.name = String(parsed.name || parsed.rule_name)
      if (parsed.description !== undefined) ruleDraft.value.description = String(parsed.description || '')
      if (parsed.gm_title !== undefined) ruleDraft.value.gm_title = String(parsed.gm_title || 'GM')
      if (parsed.dice_mechanic !== undefined) ruleDraft.value.dice_mechanic = String(parsed.dice_mechanic || '')
      if (parsed.currency_name !== undefined) ruleDraft.value.currency_name = String(parsed.currency_name || '')
      if (Array.isArray(parsed.attributes)) ruleDraft.value.attributes_csv = formatRuleAttrs(parsed.attributes)
      if (parsed.system_prompt !== undefined) ruleDraft.value.system_prompt = String(parsed.system_prompt || '')
    } catch { /* keep form draft */ }
  }
  ruleJsonMode.value = !ruleJsonMode.value
}

async function saveRule() {
  if (!ruleDraft.value.name.trim() && !ruleJsonMode.value) return
  saving.value = true
  try {
    const baseRuleId = ruleDraft.value.source_rule_id || rules.value[0]?.rule_id || ''
    const payload = ruleJsonMode.value
      ? (JSON.parse(ruleDraft.value.rawJson || '{}') as Record<string, unknown>)
      : {
          ...(!ruleDraft.value.id ? { rule_id: `custom_rule_${Date.now().toString(36)}`, source_rule_id: baseRuleId } : {}),
          rule_name: ruleDraft.value.name.trim(),
          name: ruleDraft.value.name.trim(),
          display_name: ruleDraft.value.name.trim(),
          description: ruleDraft.value.description.trim(),
          gm_title: ruleDraft.value.gm_title.trim() || 'GM',
          dice_mechanic: ruleDraft.value.dice_mechanic.trim(),
          currency_name: ruleDraft.value.currency_name.trim(),
          attributes: ruleDraft.value.attributes_csv.split(/[,，]/).map(s => s.trim()).filter(Boolean),
          system_prompt: ruleDraft.value.system_prompt.trim(),
        }
    if (ruleDraft.value.id) await catalogApi.updateRule(ruleDraft.value.id, payload)
    else await catalogApi.createRule(payload)
    ruleModalOpen.value = false
    toast.success(t('settingsSaved'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}

async function deleteRule(r: RuleSummary) {
  const ok = await toast.confirm({ title: t('delete'), content: resolveRuleTitle(r, locale.value), danger: true })
  if (!ok) return
  try {
    await catalogApi.deleteRule(r.rule_id)
    toast.success(t('deleted'))
    await load()
  } catch (err) { toast.error(errorMessage(err)) }
}

watch(() => props.mode, () => { search.value = ''; void load() })
onMounted(load)
</script>

<template>
  <DfPageShell
    :eyebrow="props.mode === 'worlds' ? 'WORLD CHRONICLE' : props.mode === 'rules' ? 'RULESETS' : props.mode === 'adventures' ? 'ADVENTURES' : props.mode === 'modules' ? 'CONTENT PACKS' : 'SANCTUARY LIBRARY'"
    :title="props.mode === 'worlds' ? t('worldsTitle') : props.mode === 'rules' ? t('navRules') : props.mode === 'adventures' ? t('adventuresLibrary') : props.mode === 'modules' ? t('modulesLibrary') : t('contentLibrary')"
  >
    <input ref="advImportInput" type="file" accept=".json,.zip,application/json,application/zip" class="hidden" @change="handleImportAdventure" />
    <input ref="modImportInput" type="file" accept=".zip,.json,application/zip,application/json" class="hidden" @change="handleImportModule" />

    <template #actions>
      <template v-if="props.mode === 'worlds'">
        <DfButton size="sm" variant="primary" @click="openWorldModal()"><Plus class="h-4 w-4" /><span>{{ t('worldsTitle') }}</span></DfButton>
      </template>
      <template v-else-if="props.mode === 'adventures'">
        <DfButton size="sm" variant="outline" @click="advScriptImportOpen = true"><BookOpen class="h-4 w-4" /><span>{{ t('advScriptImportTitle') }}</span></DfButton>
        <DfButton size="sm" variant="outline" @click="advImportInput?.click()"><Upload class="h-4 w-4" /><span>{{ t('importAdventure') }}</span></DfButton>
        <DfButton size="sm" variant="primary" @click="openAdvModal()"><Plus class="h-4 w-4" /><span>{{ t('createAdventure') }}</span></DfButton>
      </template>
      <template v-else-if="props.mode === 'modules'">
        <DfButton size="sm" variant="primary" @click="modImportInput?.click()"><Upload class="h-4 w-4" /><span>{{ t('import') }}</span></DfButton>
      </template>
      <template v-else-if="props.mode === 'rules'">
        <DfButton size="sm" variant="primary" @click="openRuleModal()"><Plus class="h-4 w-4" /><span>{{ t('createCustomRule') }}</span></DfButton>
      </template>
      <DfButton size="sm" :loading="loading" @click="load"><RefreshCw class="h-4 w-4" /><span>{{ t('refresh') }}</span></DfButton>
    </template>

    <!-- Shared Filter Bar -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div v-if="props.mode === 'library'" class="inline-flex flex-wrap rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1 text-xs">
        <button v-for="tab in (['all', 'adventures', 'worlds', 'lorebooks', 'modules'] as const)" :key="tab" type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="libraryTab === tab ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-secondary)]'" @click="libraryTab = tab">
          {{ libraryTabLabel(tab) }}
        </button>
      </div>
      <div v-else-if="props.mode === 'rules'" class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1 text-xs">
        <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="rulesSubTab === 'rules' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-secondary)]'" @click="rulesSubTab = 'rules'">{{ t('navRules') }} ({{ rules.length }})</button>
        <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="rulesSubTab === 'gameplays' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-secondary)]'" @click="rulesSubTab = 'gameplays'">{{ t('rulesGameplayModes') }} ({{ gameplays.length }})</button>
      </div>
      <div v-else />

      <div class="flex items-center gap-2">
        <div class="relative w-56">
          <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input v-model="search" type="search" :placeholder="t('search')" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-8 pr-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
        </div>
        <div v-if="props.mode === 'worlds' || props.mode === 'library'" class="w-28">
          <DfSelect v-model="langFilter" size="xs">
            <option value="">{{ t('all') }}</option>
            <option value="zh-CN">中文</option>
            <option value="en">EN</option>
          </DfSelect>
        </div>
      </div>
    </div>

    <!-- LIBRARY HUB -->
    <template v-if="props.mode === 'library'">
      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        <RouterLink to="/worlds" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Globe class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('worldsTitle') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ worlds.length }}</p></RouterLink>
        <RouterLink to="/adventures" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><ScrollText class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('adventuresLibrary') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ adventures.length }}</p></RouterLink>
        <RouterLink to="/modules" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Package class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('modulesLibrary') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ modules.length }}</p></RouterLink>
        <RouterLink to="/lorebook" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><BookOpen class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('lorebook') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ lorebooks.length }}</p></RouterLink>
        <RouterLink to="/characters" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Users class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('characterManagement') }}</h3><p class="text-xs text-[var(--text-muted)] inline-flex items-center gap-1">{{ t('open') }} <ArrowRight class="h-3 w-3" /></p></RouterLink>
        <RouterLink to="/creator" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Hammer class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('creatorStudio') }}</h3><p class="text-xs text-[var(--text-muted)] inline-flex items-center gap-1">{{ t('open') }} <ArrowRight class="h-3 w-3" /></p></RouterLink>
      </div>

      <section v-if="libraryTab === 'all' || libraryTab === 'adventures'" class="space-y-3">
        <div class="flex items-center justify-between"><h2 class="df-display text-base font-bold">{{ t('adventuresLibrary') }} ({{ filteredAdventures.length }})</h2><RouterLink to="/adventures" class="text-xs text-[var(--accent-strong)] hover:underline">{{ t('open') }} →</RouterLink></div>
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
          <article v-for="adv in filteredAdventures.slice(0, 6)" :key="String(adv.id || adv.adventure_id)" class="df-glass-panel rounded-2xl p-4 flex flex-col justify-between gap-3">
            <div><strong class="block text-sm font-bold">{{ adv.title || adv.name || adv.id }}</strong><p class="text-xs text-[var(--text-muted)] line-clamp-2 mt-1">{{ adv.description || adv.summary }}</p></div>
            <DfButton size="xs" variant="primary" @click="router.push('/create')"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
          </article>
        </div>
      </section>

      <section v-if="libraryTab === 'all' || libraryTab === 'worlds'" class="space-y-3">
        <div class="flex items-center justify-between"><h2 class="df-display text-base font-bold">{{ t('worldsTitle') }} ({{ filteredWorlds.length }})</h2><RouterLink to="/worlds" class="text-xs text-[var(--accent-strong)] hover:underline inline-flex items-center gap-1">{{ t('manageAndEdit') }} →</RouterLink></div>
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
          <article v-for="w in filteredWorlds.slice(0, 6)" :key="w.id || w.world_id" class="df-glass-panel rounded-2xl p-4 flex flex-col justify-between gap-2.5">
            <div class="space-y-1">
              <strong class="block text-sm font-bold text-[var(--text-primary)]">{{ w.name || w.world_name || w.id }}</strong>
              <p class="text-xs text-[var(--text-muted)] line-clamp-2">{{ w.description || t('noDescription') }}</p>
            </div>
            <div class="flex items-center justify-between pt-2 border-t border-[var(--border-subtle)]">
              <RouterLink :to="{ name: 'lorebook', query: { world: w.id || w.world_id } }" class="text-[11.5px] font-medium text-[var(--accent-strong)] hover:underline">{{ t('lorebook') }} →</RouterLink>
              <DfButton size="xs" variant="accent-soft" @click="router.push('/create')"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
            </div>
          </article>
        </div>
      </section>

      <section v-if="libraryTab === 'lorebooks'" class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
        <RouterLink v-for="b in lorebooks" :key="b.id" to="/lorebook" class="df-glass-panel rounded-2xl p-4 space-y-1 hover:border-[var(--accent-border)]">
          <strong class="block text-sm font-bold">{{ b.name }}</strong>
          <span class="text-xs text-[var(--text-muted)]">{{ b.id }}</span>
        </RouterLink>
      </section>

      <section v-if="libraryTab === 'modules'" class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
        <RouterLink v-for="mod in filteredModules" :key="String(mod.id || mod.module_id)" :to="{ name: 'module-detail', params: { moduleId: String(mod.id || mod.module_id) } }" class="df-glass-panel rounded-2xl p-4 space-y-1 hover:border-[var(--accent-border)]">
          <strong class="block text-sm font-bold">{{ mod.name || mod.title || mod.id }}</strong>
          <p class="text-xs text-[var(--text-muted)] line-clamp-2">{{ mod.description }}</p>
        </RouterLink>
      </section>
    </template>

    <!-- WORLDS GALLERY WITH FULL CRUD -->
    <div v-else-if="props.mode === 'worlds'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      <article v-for="w in filteredWorlds" :key="w.id || w.world_id" class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4 hover:border-[var(--accent-border)] transition-colors">
        <div class="space-y-2">
          <div class="flex items-center gap-2"><Compass class="h-4 w-4 text-[var(--accent-strong)] shrink-0" /><h3 class="df-display text-[17px] font-bold text-[var(--text-primary)]">{{ w.name || w.world_name || w.id }}</h3></div>
          <p class="text-xs text-[var(--text-secondary)] line-clamp-3 leading-relaxed">{{ w.description || t('noDescription') }}</p>
        </div>
        <div class="flex items-center justify-between pt-3 border-t border-[var(--border-subtle)]">
          <div class="flex items-center gap-1">
            <DfButton size="xs" variant="ghost" @click="openWorldModal(w)"><Edit3 class="h-3.5 w-3.5" /></DfButton>
            <DfButton size="xs" variant="ghost" @click="cloneWorld(String(w.id || w.world_id))"><Copy class="h-3.5 w-3.5" /></DfButton>
            <DfButton size="xs" variant="ghost" @click="deleteWorld(String(w.id || w.world_id), String(w.name || w.id))"><Trash2 class="h-3.5 w-3.5 text-[var(--danger)]" /></DfButton>
          </div>
          <RouterLink :to="{ name: 'lorebook', query: { world: w.id || w.world_id } }" class="text-xs font-semibold text-[var(--accent-strong)] hover:underline">{{ t('lorebook') }} →</RouterLink>
        </div>
      </article>
    </div>

    <!-- ADVENTURES DIRECTORY WITH DIRECT LAUNCH + 4-TAB EDITOR -->
    <div v-else-if="props.mode === 'adventures'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      <div v-if="!loading && !filteredAdventures.length" class="col-span-full df-glass-panel rounded-2xl py-16 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</div>
      <article v-for="adv in filteredAdventures" :key="String(adv.id || adv.adventure_id)" class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4 hover:border-[var(--accent-border)] transition-colors">
        <div class="space-y-2">
          <h3 class="df-display text-base font-bold text-[var(--text-primary)]">{{ adv.title || adv.name || adv.id }}</h3>
          <p class="text-xs text-[var(--text-secondary)] line-clamp-3">{{ adv.description || adv.summary || t('noDescription') }}</p>
        </div>
        <div class="flex items-center justify-between gap-1.5 pt-3 border-t border-[var(--border-subtle)]">
          <DfButton size="xs" variant="primary" @click="router.push('/create')"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
          <div class="flex items-center gap-1">
            <DfButton size="xs" variant="outline" @click="openAdvModal(adv)"><Edit3 class="h-3.5 w-3.5" /></DfButton>
            <DfButton size="xs" variant="outline" :title="t('copyAdventure')" @click="copyAdv(String(adv.id || adv.adventure_id))"><Copy class="h-3.5 w-3.5" /></DfButton>
            <DfButton size="xs" variant="outline" @click="exportAdv(String(adv.id || adv.adventure_id), String(adv.title || adv.name || adv.id))"><Download class="h-3.5 w-3.5" /></DfButton>
            <DfButton size="xs" variant="danger" @click="deleteAdv(String(adv.id || adv.adventure_id), String(adv.title || adv.name || adv.id))"><Trash2 class="h-3.5 w-3.5" /></DfButton>
          </div>
        </div>
      </article>
    </div>

    <!-- CONTENT MODULES DIRECTORY -->
    <div v-else-if="props.mode === 'modules'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      <div v-if="!loading && !filteredModules.length" class="col-span-full df-glass-panel rounded-2xl py-16 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</div>
      <RouterLink v-for="mod in filteredModules" :key="String(mod.id || mod.module_id)" :to="{ name: 'module-detail', params: { moduleId: String(mod.id || mod.module_id) } }" class="df-glass-panel rounded-2xl p-5 space-y-2.5 hover:border-[var(--accent-border)] transition-colors block">
        <div class="flex items-center justify-between gap-2">
          <h3 class="df-display text-base font-bold text-[var(--text-primary)] truncate">{{ mod.name || mod.title || mod.id }}</h3>
          <span v-if="mod.version" class="text-[11px] font-mono text-[var(--accent-strong)]">v{{ mod.version }}</span>
        </div>
        <p class="text-xs text-[var(--text-secondary)] line-clamp-3">{{ mod.description || t('noDescription') }}</p>
      </RouterLink>
    </div>

    <!-- RULES & GAMEPLAY MODES DIRECTORY -->
    <template v-else>
      <div v-if="rulesSubTab === 'rules'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        <article v-for="r in filteredRules" :key="r.rule_id" class="df-on-media group relative rounded-2xl overflow-hidden border border-[var(--border-subtle)] hover:border-[var(--accent-border)] min-h-[188px] p-5 flex flex-col justify-between gap-3">
          <div class="pointer-events-none absolute inset-0 bg-cover bg-center opacity-50 transition-transform duration-500 group-hover:scale-105" :style="{ backgroundImage: `url('${resolveCoverUrl(null, r.rule_id)}')` }" />
          <div class="pointer-events-none absolute inset-0" style="background: linear-gradient(180deg, rgba(10,14,24,0.58) 0%, rgba(10,14,24,0.95) 100%);" />
          <div class="relative z-10 flex items-start justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0">
              <Shield class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
              <strong class="df-display text-base font-bold text-white truncate">{{ resolveRuleTitle(r, locale) }}</strong>
            </div>
            <div class="flex gap-1 shrink-0">
              <button type="button" class="h-7 w-7 rounded-lg bg-black/45 hover:bg-black/70 grid place-items-center text-white cursor-pointer" @click="openRuleModal(r)"><Edit3 class="h-3.5 w-3.5" /></button>
              <button v-if="r.custom" type="button" class="h-7 w-7 rounded-lg bg-black/45 hover:bg-rose-900/70 grid place-items-center text-rose-300 cursor-pointer" @click="deleteRule(r)"><Trash2 class="h-3.5 w-3.5" /></button>
            </div>
          </div>
          <p class="relative z-10 text-xs text-slate-300/90 leading-relaxed line-clamp-3">{{ resolveRuleDescription(r, locale) || t('noDescription') }}</p>
          <div class="relative z-10 flex flex-wrap items-center gap-1.5 pt-1 text-[10.5px]">
            <span v-if="r.gm_title" class="px-2 py-0.5 rounded-full bg-white/12 text-amber-200 border border-white/15">{{ r.gm_title }}</span>
            <span v-if="r.dice || r.mechanics" class="px-2 py-0.5 rounded-full bg-white/12 text-slate-200 border border-white/15 font-mono">{{ r.dice || r.mechanics }}</span>
            <span v-if="r.combat_model" class="px-2 py-0.5 rounded-full bg-white/10 text-slate-300 border border-white/10">{{ r.combat_model }}</span>
            <span v-if="r.ruleset_runtime?.id" class="px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-200 border border-emerald-400/25 font-mono">{{ r.ruleset_runtime.id }}</span>
          </div>
        </article>
      </div>
      <div v-else class="grid grid-cols-1 md:grid-cols-3 gap-4">
        <p v-if="!gameplays.length" class="col-span-full df-glass-panel rounded-2xl py-14 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
        <article v-for="(gp, i) in gameplays" :key="i" class="df-glass-panel rounded-2xl p-5 space-y-2">
          <strong class="df-display text-base font-bold text-[var(--text-primary)]">{{ gp.name || gp.title || gp.id }}</strong>
          <p class="text-xs text-[var(--text-secondary)]">{{ gp.description || t('noDescription') }}</p>
        </article>
      </div>
    </template>

    <!-- World Definition Modal -->
    <DfModal :open="worldModalOpen" :title="t('worldsTitle')" width="max-w-lg" @close="worldModalOpen = false">
      <div class="space-y-3 text-xs">
        <div class="space-y-1"><label>{{ t('worldName') }}</label><DfInput v-model="worldDraft.name" /></div>
        <div class="space-y-1"><label>{{ t('description') }}</label><textarea v-model="worldDraft.description" rows="4" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" /></div>
        <div class="space-y-1"><label>{{ t('worldFieldStarterScene') }}</label><DfInput v-model="worldDraft.starter_scene" /></div>
        <div class="space-y-1"><label>{{ t('worldFieldGmStyle') }}</label><DfInput v-model="worldDraft.gm_style" /></div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="worldModalOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" :disabled="!worldDraft.name.trim()" @click="saveWorld">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <!-- 4-Tab Structured Adventure Editor + AI Draft Modal -->
    <DfModal :open="advModalOpen" :title="t('createAdventure')" width="max-w-xl" @close="advModalOpen = false">
      <div class="space-y-3.5 text-xs">
        <div class="flex gap-2">
          <DfInput v-model="advAiPrompt" :placeholder="t('openingPromptPlaceholder')" class="flex-1" />
          <DfButton size="sm" variant="accent-soft" :loading="advAiBusy" :disabled="!advAiPrompt.trim()" @click="aiDraftAdventure"><Sparkles class="h-3.5 w-3.5" /><span>{{ t('advAiDraft') }}</span></DfButton>
        </div>
        <div class="grid grid-cols-4 gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 text-[11px]">
          <button v-for="tb in (['overview', 'flow', 'encounters', 'json'] as const)" :key="tb" type="button" class="h-7 rounded-lg cursor-pointer" :class="advEditTab === tb ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="advEditTab = tb">{{ advTabLabel(tb) }}</button>
        </div>
        <template v-if="advEditTab === 'overview'">
          <div class="space-y-1"><label>{{ t('worldName') }}</label><DfInput v-model="advDraft.title" /></div>
          <div class="space-y-1"><label>{{ t('description') }}</label><textarea v-model="advDraft.description" rows="2" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" /></div>
          <div class="space-y-1"><label>{{ t('openingPrompt') }}</label><textarea v-model="advDraft.opening_prompt" rows="3" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" /></div>
        </template>
        <textarea v-else-if="advEditTab === 'flow'" v-model="advDraft.acts" rows="8" :placeholder="t('advFlowPlaceholder')" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono outline-none" />
        <textarea v-else-if="advEditTab === 'encounters'" v-model="advDraft.encounters" rows="8" :placeholder="t('advEncountersPlaceholder')" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono outline-none" />
        <textarea v-else v-model="advDraft.rawJson" rows="10" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono outline-none" />
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="advModalOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" @click="saveAdventure">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <!-- Visual Rule Template Editor with JSON Sync -->
    <DfModal :open="ruleModalOpen" :title="t('createCustomRule')" width="max-w-xl" @close="ruleModalOpen = false">
      <div class="space-y-3 text-xs">
        <div class="flex justify-end">
          <button type="button" class="text-[11px] text-[var(--accent-strong)] underline cursor-pointer" @click="toggleRuleJsonMode">{{ ruleJsonMode ? t('ruleVisualForm') : t('ruleJsonSync') }}</button>
        </div>
        <template v-if="!ruleJsonMode">
          <div class="grid grid-cols-2 gap-3">
            <div class="space-y-1"><label>{{ t('ruleSystem') }}</label><DfInput v-model="ruleDraft.name" /></div>
            <div class="space-y-1"><label>{{ t('ruleFieldHostTitle') }}</label><DfInput v-model="ruleDraft.gm_title" /></div>
            <div class="space-y-1"><label>{{ t('ruleFieldDiceMechanic') }}</label><DfInput v-model="ruleDraft.dice_mechanic" /></div>
            <div class="space-y-1"><label>{{ t('ruleFieldCurrency') }}</label><DfInput v-model="ruleDraft.currency_name" /></div>
          </div>
          <div class="space-y-1"><label>{{ t('ruleFieldAttributes') }}</label><DfInput v-model="ruleDraft.attributes_csv" /></div>
          <div class="space-y-1"><label>{{ t('description') }}</label><textarea v-model="ruleDraft.description" rows="2" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" /></div>
          <div class="space-y-1"><label>{{ t('ruleFieldSystemPrompt') }}</label><textarea v-model="ruleDraft.system_prompt" rows="4" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" /></div>
        </template>
        <textarea v-else v-model="ruleDraft.rawJson" rows="12" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono outline-none" />
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="ruleModalOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" @click="saveRule">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>
    <AdventureScriptImportModal v-model:open="advScriptImportOpen" @committed="load" />
  </DfPageShell>
</template>

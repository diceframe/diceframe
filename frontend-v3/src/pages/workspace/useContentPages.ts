import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { catalogApi, lorebookApi } from '@/api/endpoints'
import { errorMessage, peekApiCache } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import type { LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleDescription, resolveRuleTitle } from '@/lib/ruleDisplay'
import { useToastStore } from '@/stores/useToastStore'
import type { GmStyleValue } from '@/components/common/GmStyleEditor.vue'

export type ContentPageMode = 'library' | 'worlds' | 'rules' | 'adventures'
export type ContentLibraryTab = 'all' | 'adventures' | 'worlds' | 'lorebooks' | 'modules'
export type ContentRulesSubTab = 'rules' | 'gameplays'

export interface ContentWorldDraft {
  id?: string
  name: string
  description: string
  starter_scene: string
  gm_style: GmStyleValue | null
}

function parseWorldGmStyle(raw: unknown): GmStyleValue {
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    const rec = raw as Record<string, unknown>
    return {
      tone: String(rec.tone || ''),
      verbosity: rec.verbosity === 'brief' || rec.verbosity === 'detailed' ? rec.verbosity : 'normal',
      pace: rec.pace === 'slow' || rec.pace === 'fast' ? rec.pace : 'normal',
      custom_instructions: String(rec.custom_instructions || ''),
    }
  }
  return {
    tone: '',
    verbosity: 'normal',
    pace: 'normal',
    custom_instructions: typeof raw === 'string' ? raw : '',
  }
}

export function useContentPages(mode: () => ContentPageMode) {
  const router = useRouter()
  const { locale, t } = useAppLocale()
  const toast = useToastStore()

  const cachedW = peekApiCache<{ templates?: WorldSummary[]; worlds?: WorldSummary[] }>('/world-templates')
  const cachedR = peekApiCache<{ rules?: RuleSummary[] }>('/rules')
  const cachedG = peekApiCache<{ gameplays?: Array<Record<string, unknown>> }>('/gameplays')
  const cachedA = peekApiCache<{ adventures?: Array<Record<string, unknown>> }>('/adventures')
  const cachedM = peekApiCache<{ modules?: Array<Record<string, unknown>> }>('/modules')
  const cachedLb = peekApiCache<{ books?: LorebookCard[]; lorebooks?: LorebookCard[] }>('/lorebooks?scope=all')

  const worlds = ref<WorldSummary[]>(cachedW?.templates || cachedW?.worlds || [])
  const rules = ref<RuleSummary[]>(cachedR?.rules || [])
  const gameplays = ref<Array<Record<string, unknown>>>(cachedG?.gameplays || [])
  const adventures = ref<Array<Record<string, unknown>>>(cachedA?.adventures || [])
  const modules = ref<Array<Record<string, unknown>>>(cachedM?.modules || [])
  const lorebooks = ref<LorebookCard[]>(cachedLb?.books || cachedLb?.lorebooks || [])
  const modeHasSeed = (m: ContentPageMode) =>
    m === 'rules' ? Boolean(cachedR) : m === 'worlds' ? Boolean(cachedW) : m === 'adventures' ? Boolean(cachedA) : Boolean(cachedW || cachedA)
  const loading = ref(!modeHasSeed(mode()))
  const loaded = ref(modeHasSeed(mode()))
  const loadError = ref('')
  const saving = ref(false)

  // Shared search/filter controls
  const search = ref('')
  const langFilter = ref('')
  const libraryTab = ref<ContentLibraryTab>('all')
  const rulesSubTab = ref<ContentRulesSubTab>('rules')

  // World Definition CRUD Modal
  const worldModalOpen = ref(false)
  const worldDraft = ref<ContentWorldDraft>({
    name: '',
    description: '',
    starter_scene: '',
    gm_style: parseWorldGmStyle(null),
  })

  // Visual Adventures & Rules Modals
  const advModalOpen = ref(false)
  const editingAdventure = ref<Record<string, unknown> | null>(null)
  const advScriptImportOpen = ref(false)

  const ruleModalOpen = ref(false)
  const editingRule = ref<RuleSummary | null>(null)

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

  let loadSeq = 0

  async function load() {
    const requestSeq = ++loadSeq
    const requestMode = mode()
    const requestLocale = locale.value
    const isCurrent = () => requestSeq === loadSeq && mode() === requestMode && locale.value === requestLocale
    loading.value = true
    loadError.value = ''
    try {
      const m = requestMode
      const needWorlds = m === 'library' || m === 'worlds'
      const needRules = m === 'rules'
      const needAdv = m === 'library' || m === 'adventures'
      const needMod = m === 'library'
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
      // A newer mode/locale request owns the page now: never write stale
      // data, errors or loading flags over it.
      if (!isCurrent()) return
      const relevant = [needWorlds ? wTpl : null, needRules ? r : null, needAdv ? a : null].filter(Boolean)
      if (relevant.length && relevant.every(x => x?.status === 'rejected') && !loaded.value) {
        loadError.value = errorMessage((relevant[0] as PromiseRejectedResult).reason)
        return
      }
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
      loaded.value = true
    } finally {
      if (isCurrent()) loading.value = false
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
      gm_style: parseWorldGmStyle(rec.gm_style),
    }
    worldModalOpen.value = true
  }

  async function saveWorld() {
    if (!worldDraft.value.name.trim()) return
    saving.value = true
    try {
      const style = parseWorldGmStyle(worldDraft.value.gm_style)
      const hasStyle = Boolean(
        style.tone.trim()
        || style.verbosity !== 'normal'
        || style.pace !== 'normal'
        || style.custom_instructions.trim(),
      )
      const payload = {
        name: worldDraft.value.name.trim(),
        description: worldDraft.value.description.trim(),
        world_setting: worldDraft.value.description.trim(),
        starter_scene: worldDraft.value.starter_scene.trim() || undefined,
      }
      let savedWorldId = worldDraft.value.id || ''
      if (savedWorldId) {
        await lorebookApi.updateWorld(savedWorldId, payload)
      } else {
        const created = await lorebookApi.createWorld(payload)
        savedWorldId = String(created.world_id || created.world?.id || created.world?.world_id || '')
      }
      if (savedWorldId && (hasStyle || worldDraft.value.id)) {
        await lorebookApi.updateWorldGmStyle(
          savedWorldId,
          hasStyle ? { ...style } : null,
        ).catch(() => {})
      }
      worldModalOpen.value = false
      toast.success(t('saved'))
      await load()
    } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
  }

  async function cloneWorld(id: string) {
    try { await lorebookApi.cloneWorld(id); toast.success(t('saved')); await load() } catch (err) { toast.error(errorMessage(err)) }
  }
  async function deleteWorld(id: string, name: string) {
    if (!(await toast.confirm({ title: t('delete'), content: name, danger: true }))) return
    try { await lorebookApi.deleteWorld(id); toast.success(t('deleted')); await load() } catch (err) { toast.error(errorMessage(err)) }
  }

  // Adventures Structured Editor
  function openAdvModal(adv?: Record<string, unknown>) {
    editingAdventure.value = adv || null
    advModalOpen.value = true
  }

  async function copyAdv(id: string) {
    try {
      await catalogApi.copyAdventure(id)
      toast.success(t('saved'))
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

  function launchWithAdventure(adv: Record<string, unknown>) {
    const id = String(adv.adventure_id || adv.id || '').trim()
    if (!id) { void router.push({ path: '/create' }); return }
    const sourceKind = String(adv.source_kind || (adv.custom ? 'user' : 'builtin')).trim()
    const sourceId = String(adv.source_id || '').trim()
    void router.push({
      path: '/create',
      query: {
        adventure_id: id,
        source_kind: sourceKind,
        ...(sourceId ? { source_id: sourceId } : {}),
      },
    })
  }

  function launchWithWorld(w: WorldSummary) {
    const id = String(w.id || w.world_id || '')
    void router.push(id ? { path: '/create', query: { world_id: id } } : { path: '/create' })
  }

  function openRuleModal(r?: RuleSummary) {
    editingRule.value = r || null
    ruleModalOpen.value = true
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

  watch(mode, (next) => {
    search.value = ''
    loaded.value = modeHasSeed(next) || (next === 'rules' ? rules.value.length > 0 : next === 'worlds' ? worlds.value.length > 0 : next === 'adventures' ? adventures.value.length > 0 : worlds.value.length > 0 || adventures.value.length > 0)
    void load()
  })
  watch(locale, () => { void load() })
  onMounted(load)

  return {
    worlds,
    rules,
    gameplays,
    adventures,
    modules,
    lorebooks,
    loading,
    loaded,
    loadError,
    saving,
    search,
    langFilter,
    libraryTab,
    rulesSubTab,
    worldModalOpen,
    worldDraft,
    advModalOpen,
    editingAdventure,
    advScriptImportOpen,
    ruleModalOpen,
    editingRule,
    filteredWorlds,
    filteredRules,
    filteredAdventures,
    filteredModules,
    load,
    openWorldModal,
    saveWorld,
    cloneWorld,
    deleteWorld,
    openAdvModal,
    copyAdv,
    exportAdv,
    deleteAdv,
    handleImportAdventure,
    launchWithAdventure,
    launchWithWorld,
    openRuleModal,
    deleteRule,
  }
}

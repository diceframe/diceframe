<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NButton } from 'naive-ui'
import { useLocale } from '@/composables/useLocale'
import { useConfirm } from '@/composables/useConfirm'
import { usePrompt } from '@/composables/usePrompt'
import { creatorApi, type CreatorAdventureStructure, type CreatorDiagnostic, type CreatorManuscriptReference, type CreatorProject } from '@/api/creator'
import { moduleApi } from '@/api/modules'
import { pluginApi } from '@/api/plugins'
import { promptEnableAfterInstall } from '@/features/plugins/installEnable'
import type { AgentTask } from '@/api/assistant'
import { creatorCopy, creatorSyncCopy } from './copy'
import { creatorEditorCopy } from './editorCopy'
import { detectProjectKind } from './contentOverview'
import CreatorAssistantPanel from './CreatorAssistantPanel.vue'
import SubmissionWizard from './SubmissionWizard.vue'
import ManuscriptWorkspace from './manuscript/ManuscriptWorkspace.vue'
import CenterViews from './workbench/CenterViews.vue'
import { buildNav, defaultSelection, type NavItem } from './workbench/nav'
import type { ManuscriptDiff } from './manuscript/diff'
import { diffLines, summarize } from './manuscript/diff'
import { runProgress } from './progress'

const route = useRoute()
const router = useRouter()
const { locale, t } = useLocale()
const zh = computed(() => locale.value === 'zh-CN')
const { confirm } = useConfirm()
const { prompt } = usePrompt()
const copy = computed(() => creatorCopy(locale.value))
const syncCopy = computed(() => creatorSyncCopy(locale.value))
const editorCopy = computed(() => creatorEditorCopy(locale.value))

const projectId = computed(() => String(route.params.projectId || ''))
const initialPrompt = computed(() => String(route.query.prompt || ''))
const project = ref<CreatorProject | null>(null)
const loading = ref(true)
const error = ref('')
const notice = ref('')
const projectAction = ref('')

const projectStage = ref<'draft' | 'validated' | 'built' | 'submission'>('draft')

const projectKind = computed<string>(() => project.value?.files ? detectProjectKind(project.value.files) : 'adventure')
const kindLabel = computed(() => ({ adventure: zh.value ? '冒险' : 'Adventure', rule: zh.value ? '规则' : 'Rule', gameplay: zh.value ? '玩法' : 'Gameplay', toolkit: zh.value ? '工具' : 'Toolkit' }[projectKind.value] || projectKind.value))
const hasManuscript = computed(() => Object.keys(project.value?.files || {}).some(path => path.startsWith('manuscript/')))
const manuscriptDiff = ref<Record<string, ManuscriptDiff>>({})
const pendingAgentUpdate = ref<{ revision: number; paths: string[] } | null>(null)
const previewRefreshToken = ref(0)

const agentTask = ref<AgentTask | null>(null)
const run = computed(() => runProgress(agentTask.value, zh.value))

const manuscriptReferences = ref<CreatorManuscriptReference[]>([])
const adventureStructure = ref<CreatorAdventureStructure[]>([])
async function loadCompile() {
  if (!project.value) return
  try {
    const report = await creatorApi.compile(project.value.id)
    manuscriptReferences.value = Array.isArray(report.references) ? report.references : []
    adventureStructure.value = Array.isArray(report.structure) ? report.structure : []
  } catch { /* keep previous report */ }
}

// ── Unified navigation ──────────────────────────────────────
const navGroups = computed(() => buildNav(project.value?.files || {}, projectKind.value, zh.value))
const selection = ref<NavItem | null>(null)
const navSearch = ref('')
const openGroups = ref<Record<string, boolean>>({})
const aiCollapsed = ref(false)
const menuOpen = ref(false)
const navOpen = ref(false)

// ── Resizable workbench panes (persisted to localStorage) ──
const DEFAULT_NAV_WIDTH = 232
const DEFAULT_AI_WIDTH = 360
const MIN_NAV_WIDTH = 180
const MAX_NAV_WIDTH = 420
const MIN_AI_WIDTH = 280
const MAX_AI_WIDTH = 640
const MIN_CENTER_WIDTH = 320
const RAIL_WIDTH = 56
const NAV_WIDTH_KEY = 'df.creator.navWidth'
const AI_WIDTH_KEY = 'df.creator.aiWidth'

function readStoredWidth(key: string, fallback: number, min: number, max: number): number {
  try {
    const raw = Number(window.localStorage.getItem(key))
    if (Number.isFinite(raw) && raw >= min && raw <= max) return Math.round(raw)
  } catch { /* ignore storage restrictions */ }
  return fallback
}
function persistWidth(key: string, value: number) {
  try { window.localStorage.setItem(key, String(Math.round(value))) } catch { /* ignore */ }
}

const bodyEl = ref<HTMLElement | null>(null)
const assistantRef = ref<{ ask: (prompt: string) => void } | null>(null)
const navWidth = ref(readStoredWidth(NAV_WIDTH_KEY, DEFAULT_NAV_WIDTH, MIN_NAV_WIDTH, MAX_NAV_WIDTH))
const aiWidth = ref(readStoredWidth(AI_WIDTH_KEY, DEFAULT_AI_WIDTH, MIN_AI_WIDTH, MAX_AI_WIDTH))
const draggingPane = ref<'nav' | 'ai' | null>(null)
let activePointerCleanup: (() => void) | null = null

function clampPaneWidths() {
  const bodyWidth = bodyEl.value?.clientWidth ?? 0
  if (bodyWidth <= 900) return
  const available = Math.max(MIN_NAV_WIDTH + (aiCollapsed.value ? 44 : MIN_AI_WIDTH), bodyWidth - RAIL_WIDTH - MIN_CENTER_WIDTH - 10)
  const rightTaken = aiCollapsed.value ? 44 : aiWidth.value
  if (navWidth.value + rightTaken > available) {
    if (!aiCollapsed.value) {
      const nextAi = Math.max(MIN_AI_WIDTH, available - navWidth.value)
      aiWidth.value = Math.min(MAX_AI_WIDTH, Math.round(nextAi))
    }
    const nextRight = aiCollapsed.value ? 44 : aiWidth.value
    if (navWidth.value + nextRight > available) {
      navWidth.value = Math.max(MIN_NAV_WIDTH, Math.min(MAX_NAV_WIDTH, Math.round(available - nextRight)))
    }
  }
}

function stepPaneWidth(pane: 'nav' | 'ai', delta: number) {
  const bodyWidth = bodyEl.value?.clientWidth || window.innerWidth
  if (pane === 'nav') {
    const rightTaken = aiCollapsed.value ? 44 : aiWidth.value
    const maxAllowed = Math.min(MAX_NAV_WIDTH, Math.max(MIN_NAV_WIDTH, bodyWidth - RAIL_WIDTH - rightTaken - MIN_CENTER_WIDTH))
    navWidth.value = Math.round(Math.max(MIN_NAV_WIDTH, Math.min(maxAllowed, navWidth.value + delta)))
    persistWidth(NAV_WIDTH_KEY, navWidth.value)
  } else {
    const maxAllowed = Math.min(MAX_AI_WIDTH, Math.max(MIN_AI_WIDTH, bodyWidth - RAIL_WIDTH - navWidth.value - MIN_CENTER_WIDTH))
    aiWidth.value = Math.round(Math.max(MIN_AI_WIDTH, Math.min(maxAllowed, aiWidth.value - delta)))
    persistWidth(AI_WIDTH_KEY, aiWidth.value)
  }
}

function onSplitterKeydown(pane: 'nav' | 'ai', e: KeyboardEvent) {
  if (e.key === 'ArrowLeft') { e.preventDefault(); stepPaneWidth(pane, -16) }
  else if (e.key === 'ArrowRight') { e.preventDefault(); stepPaneWidth(pane, 16) }
  else if (e.key === 'Home') { e.preventDefault(); resetPaneWidth(pane) }
}

function startPaneResize(pane: 'nav' | 'ai', e: PointerEvent) {
  e.preventDefault()
  activePointerCleanup?.()
  draggingPane.value = pane
  const startX = e.clientX
  const startNav = navWidth.value
  const startAi = aiWidth.value
  const bodyWidth = bodyEl.value?.clientWidth || window.innerWidth
  const onMove = (ev: PointerEvent) => {
    const dx = ev.clientX - startX
    if (pane === 'nav') {
      const rightTaken = aiCollapsed.value ? 44 : aiWidth.value
      const maxAllowed = Math.min(MAX_NAV_WIDTH, Math.max(MIN_NAV_WIDTH, bodyWidth - RAIL_WIDTH - rightTaken - MIN_CENTER_WIDTH))
      navWidth.value = Math.round(Math.max(MIN_NAV_WIDTH, Math.min(maxAllowed, startNav + dx)))
    } else {
      const maxAllowed = Math.min(MAX_AI_WIDTH, Math.max(MIN_AI_WIDTH, bodyWidth - RAIL_WIDTH - navWidth.value - MIN_CENTER_WIDTH))
      aiWidth.value = Math.round(Math.max(MIN_AI_WIDTH, Math.min(maxAllowed, startAi - dx)))
    }
  }
  const onUp = () => {
    draggingPane.value = null
    persistWidth(pane === 'nav' ? NAV_WIDTH_KEY : AI_WIDTH_KEY, pane === 'nav' ? navWidth.value : aiWidth.value)
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    window.removeEventListener('pointercancel', onUp)
    window.removeEventListener('blur', onUp)
    activePointerCleanup = null
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', onUp)
  window.addEventListener('blur', onUp)
  activePointerCleanup = onUp
}
function resetPaneWidth(pane: 'nav' | 'ai') {
  if (pane === 'nav') {
    navWidth.value = DEFAULT_NAV_WIDTH
    persistWidth(NAV_WIDTH_KEY, DEFAULT_NAV_WIDTH)
  } else {
    aiWidth.value = DEFAULT_AI_WIDTH
    persistWidth(AI_WIDTH_KEY, DEFAULT_AI_WIDTH)
  }
  clampPaneWidths()
}
onMounted(() => {
  clampPaneWidths()
  window.addEventListener('resize', clampPaneWidths)
})
onBeforeUnmount(() => {
  activePointerCleanup?.()
  window.removeEventListener('resize', clampPaneWidths)
})

const filteredGroups = computed(() => {
  const needle = navSearch.value.trim().toLowerCase()
  if (!needle) return navGroups.value
  return navGroups.value
    .map(group => ({ ...group, items: group.items.filter(item => item.label.toLowerCase().includes(needle) || (item.path || '').toLowerCase().includes(needle)) }))
    .filter(group => group.items.length)
})

const manuscriptRef = ref<{ isDirty?: boolean; confirmDiscard: () => Promise<boolean> } | null>(null)
const centerRef = ref<{ hasUnsavedChanges?: boolean; confirmDiscard: () => Promise<boolean> } | null>(null)
const createMenuWrapEl = ref<HTMLElement | null>(null)

async function confirmLeaveCurrentEditor(nextView?: string): Promise<boolean> {
  const currentView = selection.value?.view
  if (currentView === 'manuscript') {
    if (nextView === 'manuscript') return true
    return manuscriptRef.value ? await manuscriptRef.value.confirmDiscard() : true
  }
  return centerRef.value ? await centerRef.value.confirmDiscard() : true
}

async function selectItem(item: NavItem) {
  if (selection.value?.id === item.id && selection.value?.path === item.path) {
    navOpen.value = false
    return
  }
  if (!(await confirmLeaveCurrentEditor(item.view))) return
  selection.value = item
  navOpen.value = false
}
async function selectPath(path: string, opts?: { force?: boolean }) {
  if (selection.value?.path === path) return
  for (const group of navGroups.value) {
    const found = group.items.find(item => item.path === path)
    if (found) {
      if (!opts?.force && !(await confirmLeaveCurrentEditor(found.view))) return
      selection.value = found
      return
    }
  }
  if (!opts?.force && !(await confirmLeaveCurrentEditor('source'))) return
  selection.value = { id: `src:${path}`, label: path, view: 'source', path }
}
// Always open the raw source for a path, even when a structured form also maps it.
async function openSource(path: string) {
  if (!(await confirmLeaveCurrentEditor('source'))) return
  selection.value = { id: `src:${path}`, label: path, view: 'source', path }
}
// In source view, offer a way back when this path also has a structured form.
const structuredForPath = computed(() => {
  if (selection.value?.view !== 'source') return null
  const path = selection.value?.path
  if (!path) return null
  for (const group of navGroups.value) {
    const found = group.items.find(item => item.path === path && item.view !== 'source' && item.view !== 'manuscript')
    if (found) return found
  }
  return null
})
function backToForm() {
  if (structuredForPath.value) selection.value = structuredForPath.value
}

// ── Lifecycle strip: 写作 → 结构 → 机制 → 打包 ──────────────
const hasManuscriptFiles = computed(() => Object.keys(project.value?.files || {}).some(path => path.startsWith('manuscript/')))
const hasAdventureJson = computed(() => Object.keys(project.value?.files || {}).some(path => path.endsWith('adventure.json')))
const hasRuleFile = computed(() => Object.keys(project.value?.files || {}).some(path => /(^|\/)content\/rules\//.test(path)))
const hasAssetFile = computed(() => Object.keys(project.value?.files || {}).some(path => /(^|\/)content\//.test(path) || path.startsWith('docs/')))
const lifecycle = computed(() => [
  { key: 'write', icon: '✎', label: zh.value ? '写作' : 'Write', state: hasManuscriptFiles.value || hasAdventureJson.value ? 'done' : 'todo' },
  { key: 'structure', icon: '☍', label: zh.value ? '结构' : 'Structure', state: hasManuscriptFiles.value || hasAdventureJson.value ? 'done' : 'todo' },
  { key: 'mechanisms', icon: '⚙', label: zh.value ? '机制' : 'Mechanics', state: hasRuleFile.value ? 'done' : 'opt' },
  { key: 'assets', icon: '◈', label: zh.value ? '资产' : 'Assets', state: hasAssetFile.value ? 'done' : 'opt' },
  { key: 'pack', icon: '⬡', label: zh.value ? '打包' : 'Package', state: projectStage.value !== 'draft' ? 'done' : 'todo' },
])
const activePhase = computed(() => {
  const view = selection.value?.view || 'overview'
  if (view === 'manuscript' || view === 'scenes') return 'write'
  if (view === 'structure') return 'structure'
  if (view === 'mechanisms' || view === 'rule') return 'mechanisms'
  if (view === 'assets' || view === 'entity' || view === 'lorebook') return 'assets'
  return ''
})
function firstItemByView(views: Array<string>): NavItem | null {
  for (const group of navGroups.value) {
    const found = group.items.find(item => views.includes(item.view))
    if (found) return found
  }
  return null
}
async function goPhase(key: string) {
  if (key === 'pack') { void runValidate(); return }
  if (key === 'assets') {
    if (!(await confirmLeaveCurrentEditor('assets'))) return
    selection.value = { id: 'assets', label: zh.value ? '资产' : 'Assets', view: 'assets' }
    return
  }
  if (key === 'mechanisms') {
    if (!(await confirmLeaveCurrentEditor('mechanisms'))) return
    selection.value = { id: 'mechanisms', label: zh.value ? '机制' : 'Mechanics', view: 'mechanisms' }
    return
  }
  const views = key === 'write' ? ['manuscript', 'scenes']
    : key === 'structure' ? ['structure', 'scenes']
      : ['rule']
  const target = firstItemByView(views)
  if (target) {
    if (!(await confirmLeaveCurrentEditor(target.view))) return
    selection.value = target
    return
  }
  notice.value = key === 'mechanisms'
    ? (zh.value ? '机制默认用现成规则（可玩）；要自定义规则请新建「规则」工程。' : 'Uses built-in rules by default; create a Rule project to customize.')
    : (zh.value ? '还没有内容，先写正文。' : 'Nothing yet — write first.')
}
// Add a sub-module IN PLACE inside the current project — stay in the same pack.
function subSlug(): string {
  return (project.value?.name || 'mod').trim().toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^-+|-+$/g, '') || 'mod'
}
function subFiles(kind: 'rule' | 'gameplay' | 'toolkit'): Record<string, string> {
  const slug = subSlug()
  if (kind === 'rule') {
    return {
      [`content/rules/${slug}.json`]: JSON.stringify({
        rule_id: slug, rule_name: project.value?.name || slug, description: '',
        dice_system: 'd20', combat_model: 'hp_based',
        check_mechanic: { dice: 'd20', comparison: 'roll_plus_modifier_gte_target', critical: { success: 20, failure: 1 } },
        max_check_dc: 20, hp_formula: '10 + CON', attributes: [], skills: [], attribute_points: 60,
      }, null, 2),
    }
  }
  if (kind === 'gameplay') {
    return { 'docs/gameplay-design.md': `# ${project.value?.name || '玩法'} 设计\n\n## 回合与阶段\n\n在这里写清楚一局怎么推进。\n\n## 玩家动作与状态\n\n## 胜负条件\n` }
  }
  return { 'runtime/server.py': `"""工具插件入口（骨架）。实现一个可被 AI 调用的工具。"""\nfrom src.plugin_sdk import ToolRuntime\n\nruntime = ToolRuntime()\n\n# @runtime.tool(name="my_tool", ...)\n# def my_tool(arguments, context):\n#     ...\n\nif __name__ == "__main__":\n    runtime.run()\n` }
}
async function createSub(kind: 'rule' | 'gameplay' | 'toolkit') {
  if (!project.value || projectAction.value) return
  const files = subFiles(kind)
  const path = Object.keys(files)[0]
  projectAction.value = 'save'
  try {
    const r = await creatorApi.update(project.value.id, { expected_revision: project.value.revision, files })
    project.value = r.project
    notice.value = zh.value ? `已在当前工程添加「${kind === 'rule' ? '规则' : kind === 'gameplay' ? '玩法' : '工具'}」，仍在同一个包里` : 'Added in this project'
    void selectPath(path)
  } catch (e) { error.value = String(e) }
  finally { projectAction.value = '' }
}
// Imported files (for example a lorebook exported from the local library) are
// written into the pack together with the contributes declaration they need.
async function importFiles(files: Record<string, string>) {
  if (!project.value || projectAction.value) return
  projectAction.value = 'save'
  try {
    const merged = { ...files }
    try {
      const manifest = JSON.parse(project.value.files['plugin.json'] || '{}') as Record<string, unknown>
      const contributes = { ...((manifest.contributes as Record<string, unknown>) || {}) }
      const declared = Array.isArray(contributes.lorebooks) ? (contributes.lorebooks as string[]) : []
      if (!declared.includes('content/lorebooks/*.json')) contributes.lorebooks = [...declared, 'content/lorebooks/*.json']
      manifest.contributes = contributes
      merged['plugin.json'] = JSON.stringify(manifest, null, 2)
    } catch { /* keep plugin.json untouched when it is not valid JSON */ }
    const r = await creatorApi.update(project.value.id, { expected_revision: project.value.revision, files: merged })
    project.value = r.project
    notice.value = zh.value ? '已从本机导入资料册，并登记到当前包' : 'Imported a lorebook and declared it in this pack'
  } catch (e) { error.value = String(e) }
  finally { projectAction.value = '' }
}
function toggleGroup(id: string) { openGroups.value[id] = !openGroups.value[id] }
function isGroupOpen(id: string): boolean { return navSearch.value ? true : (openGroups.value[id] ?? true) }

watch(navGroups, groups => {
  if (!selection.value || !groups.some(group => group.items.some(item => item.id === selection.value!.id))) {
    selection.value = defaultSelection(groups)
  }
}, { immediate: true })

// ── Publish ─────────────────────────────────────────────────
const publishOpen = ref(false)
type PublishStep = 'idle' | 'running' | 'ok' | 'fail'
const publishValidate = ref<PublishStep>('idle')
const publishBuild = ref<PublishStep>('idle')
const publishSubmit = ref<PublishStep>('idle')
const publishErrors = ref<string[]>([])
const publishDiagnostics = ref<CreatorDiagnostic[]>([])
const displayedPublishDiagnostics = computed<CreatorDiagnostic[]>(() => (
  publishDiagnostics.value.length
    ? publishDiagnostics.value
    : publishErrors.value.map(message => ({ code: 'validation_error', message }))
))
const validateDiagnostics = ref<CreatorDiagnostic[]>([])
const builtFileName = ref('')
const submissionPluginId = ref('')
const submissionVersion = ref('')

function deriveDiagnostics(
  rawDiagnostics: CreatorDiagnostic[] | undefined,
  messages: string[],
): CreatorDiagnostic[] {
  if (Array.isArray(rawDiagnostics) && rawDiagnostics.length) return rawDiagnostics
  return messages.map(message => {
    const missingSchema = /config\.schema\.json/i.test(message) && !project.value?.files['config.schema.json']
    return missingSchema
      ? {
          code: 'plugin_config_schema_missing',
          message,
          fix_action: 'create_empty_config_schema',
          target_path: 'config.schema.json',
        }
      : { code: 'validation_error', message }
  })
}

async function applyDiagnosticFix(diag: CreatorDiagnostic) {
  if (!project.value || projectAction.value) return
  if (diag.fix_action === 'create_empty_config_schema') {
    const targetPath = (diag.target_path || 'config.schema.json').trim() || 'config.schema.json'
    const ok = await saveFileContent(targetPath, JSON.stringify({ type: 'object', properties: {} }, null, 2) + '\n')
    if (!ok) return
    validateDiagnostics.value = []
    publishDiagnostics.value = []
    error.value = ''
    if (publishOpen.value) await runPublish()
    else await runValidate()
  }
}

async function sendDiagnosticsToAi(diagnostics: CreatorDiagnostic[]) {
  if (!diagnostics.length) return
  aiCollapsed.value = false
  await nextTick()
  const summary = diagnostics.map((d, idx) => `${idx + 1}. ${d.message}`).join('\n')
  const prompt = zh.value
    ? `当前工程打包/预检未通过，请帮我检查并修复以下问题：\n${summary}`
    : `Project validation/packaging failed. Please inspect and fix the following issues:\n${summary}`
  assistantRef.value?.ask(prompt)
}

async function runValidate() {
  if (!project.value) return
  notice.value = ''
  error.value = ''
  validateDiagnostics.value = []
  try {
    const r = await creatorApi.validate(project.value.id)
    const packageErrors = r.package_check && !r.package_check.ok ? r.package_check.errors : []
    if (r.ok && !packageErrors.length) {
      projectStage.value = 'validated'
      notice.value = zh.value ? '预检通过' : 'Validation passed'
    } else {
      const msgs = packageErrors.length ? packageErrors : (r.errors || [])
      validateDiagnostics.value = deriveDiagnostics(r.diagnostics, msgs)
      error.value = msgs.join('；')
    }
  } catch (e) { error.value = String(e) }
}

async function runPublish() {
  if (!project.value) return
  publishOpen.value = true; menuOpen.value = false
  publishValidate.value = 'running'; publishBuild.value = 'idle'; publishSubmit.value = 'idle'
  publishErrors.value = []; publishDiagnostics.value = []
  try {
    const r = await creatorApi.validate(project.value.id)
    const packageErrors = r.package_check && !r.package_check.ok
      ? r.package_check.errors.map(item => `${zh.value ? '安装前检查' : 'Pre-install check'}：${item}`) : []
    if (r.ok && !packageErrors.length) { publishValidate.value = 'ok'; projectStage.value = 'validated' }
    else {
      publishValidate.value = 'fail'
      publishErrors.value = packageErrors.length ? packageErrors : (r.errors || [])
      publishDiagnostics.value = deriveDiagnostics(r.diagnostics, publishErrors.value)
      return
    }
  } catch (e) { publishValidate.value = 'fail'; publishErrors.value = [String(e)]; return }
  publishBuild.value = 'running'
  try {
    const response = await creatorApi.build(project.value.id, project.value.revision)
    const blob = await response.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    const filename = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] || project.value.id + '.dfplugin'
    builtFileName.value = filename
    a.href = url; a.download = filename; a.click(); URL.revokeObjectURL(url)
    publishBuild.value = 'ok'; projectStage.value = 'built'
  } catch (e) { publishBuild.value = 'fail'; publishErrors.value = [String(e)]; return }
  publishSubmit.value = 'running'
  try {
    const r = await creatorApi.submission(project.value.id, project.value.revision)
    if (r.ok) {
      const sub = r.submission as Record<string, unknown> | null
      submissionPluginId.value = String(sub?.plugin_id || project.value.id)
      submissionVersion.value = String(sub?.release_tag || '1.0').replace(/^v/, '')
      publishSubmit.value = 'ok'; projectStage.value = 'submission'
    } else { publishSubmit.value = 'fail'; publishErrors.value = [r.error || ''] }
  } catch (e) { publishSubmit.value = 'fail'; publishErrors.value = [String(e)] }
}

// ── Project actions ─────────────────────────────────────────
async function saveFileContent(path: string, content: string): Promise<boolean> {
  if (!project.value || projectAction.value) return false
  projectAction.value = 'save'
  error.value = ''
  try {
    const r = await creatorApi.update(project.value.id, { expected_revision: project.value.revision, files: { [path]: content } })
    project.value = r.project
    if (path.startsWith('manuscript/')) { manuscriptDiff.value = {}; void loadCompile() }
    notice.value = zh.value ? '已保存' : 'Saved'
    return true
  } catch (e) {
    error.value = String(e)
    return false
  } finally {
    projectAction.value = ''
  }
}

async function deleteFile(path: string) {
  if (!project.value || projectAction.value) return
  if (!(await confirm({ content: zh.value ? `确定删除文件 ${path}？` : `Delete ${path}?` }))) return
  projectAction.value = 'save'
  try {
    const r = await creatorApi.update(project.value.id, { expected_revision: project.value.revision, remove: [path] })
    project.value = r.project
    if (selection.value?.path === path) selection.value = defaultSelection(navGroups.value)
    if (path.startsWith('manuscript/')) { manuscriptDiff.value = {}; void loadCompile() }
  } catch (e) { error.value = String(e) }
  finally { projectAction.value = '' }
}

const createMenuOpen = ref(false)
function onDocumentClick(event: MouseEvent) {
  if (!createMenuOpen.value) return
  const target = event.target as Node | null
  if (target && createMenuWrapEl.value?.contains(target)) return
  createMenuOpen.value = false
}
function onDocumentKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && createMenuOpen.value) createMenuOpen.value = false
}
function sanitizeFileSlug(raw: string): string {
  return raw.trim().toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '')
}
async function quickCreateFile(kind: 'manuscript' | 'npc' | 'location' | 'encounter' | 'item') {
  createMenuOpen.value = false
  if (!project.value || projectAction.value) return
  const defaultTitle = {
    manuscript: editorCopy.value.defaultManuscriptTitle,
    npc: editorCopy.value.defaultNpcTitle,
    location: editorCopy.value.defaultLocationTitle,
    encounter: editorCopy.value.defaultEncounterTitle,
    item: editorCopy.value.defaultItemTitle,
  }[kind]
  const rawName = await prompt({
    title: editorCopy.value.promptNewFileName,
    defaultValue: defaultTitle,
  })
  if (!rawName || !rawName.trim()) return
  const title = rawName.trim()
  const slug = sanitizeFileSlug(title) || `${kind}-${Date.now().toString(36).slice(-4)}`
  let path = ''
  let content = ''
  if (kind === 'manuscript') {
    let seq = Object.keys(project.value.files).filter(p => p.startsWith('manuscript/')).length + 1
    path = `manuscript/${String(seq).padStart(2, '0')}-${slug}.md`
    while (project.value.files[path] !== undefined) {
      seq += 1
      path = `manuscript/${String(seq).padStart(2, '0')}-${slug}.md`
    }
    content = editorCopy.value.manuscriptScaffold(title)
  } else {
    const folder = { npc: 'npcs', location: 'locations', encounter: 'encounters', item: 'items' }[kind]
    path = `content/${folder}/${slug}.json`
    if (project.value.files[path] !== undefined) {
      error.value = editorCopy.value.targetFileExists(path)
      return
    }
    content = JSON.stringify({ kind, id: slug, name: title, description: '' }, null, 2) + '\n'
  }
  const ok = await saveFileContent(path, content)
  if (ok) void selectPath(path, { force: true })
}

async function renameFile(oldPath: string) {
  if (!project.value || projectAction.value || oldPath === 'plugin.json') return
  const nextRaw = await prompt({ title: editorCopy.value.promptRenamePath, defaultValue: oldPath })
  const nextPath = (nextRaw || '').trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '')
  if (!nextPath || nextPath === oldPath) return
  if (project.value.files[nextPath] !== undefined) {
    error.value = editorCopy.value.targetFileExists(nextPath)
    return
  }
  const content = project.value.files[oldPath] ?? ''
  projectAction.value = 'save'
  try {
    const r = await creatorApi.update(project.value.id, {
      expected_revision: project.value.revision,
      files: { [nextPath]: content },
      remove: [oldPath],
    })
    project.value = r.project
    if (oldPath.startsWith('manuscript/') || nextPath.startsWith('manuscript/')) {
      manuscriptDiff.value = {}
      void loadCompile()
    }
    void selectPath(nextPath, { force: true })
    notice.value = editorCopy.value.renamedNotice(nextPath)
  } catch (e) { error.value = String(e) }
  finally { projectAction.value = '' }
}

async function deleteProject() {
  if (!project.value) return
  if (!(await confirm({ content: copy.value.projectDeleteConfirm }))) return
  projectAction.value = 'delete'
  try { await creatorApi.delete(project.value.id); router.push({ name: 'creator' }) }
  catch (e) { error.value = String(e) }
  finally { projectAction.value = '' }
}

async function installLocal() {
  if (!project.value) return
  menuOpen.value = false
  // Reinstall overwrites the same plugin id; warn that it refreshes any save using it.
  if (!(await confirm({ content: zh.value
    ? '将安装 / 更新本机同 id 的内容包，可能影响正在引用它的存档。继续？'
    : 'Install/update the local pack (same id). Saves that reference it may see new content. Continue?' }))) return
  try {
    const r = await creatorApi.install(project.value.id, project.value.revision)
    const installed = r.install || {}
    if (r.ok && installed.ok !== false) {
      notice.value = zh.value ? '已安装到本机' : 'Installed locally'
      // Fresh installs are disabled; the pack contributes nothing until enabled.
      await promptEnableAfterInstall({
        id: installed.id || project.value.id,
        name: project.value.name,
        enabled: (installed as { enabled?: boolean }).enabled,
      })
    } else {
      notice.value = installed.error || r.error || (r.errors || [])[0] || (zh.value ? '安装失败' : 'Install failed')
    }
  } catch (e) { error.value = String(e) }
}

// Local playtest: build+install+enable and start a game with a starter
// character. Rules without a quick preset fall back to the create wizard.
const playtestRunning = ref(false)
function projectRuleId(): string {
  const files = project.value?.files || {}
  for (const path of Object.keys(files)) {
    if (!/(^|\/)content\/rules\/[^/]+\.json$/.test(path)) continue
    try {
      const rule = JSON.parse(files[path]) as { rule_id?: unknown }
      if (rule.rule_id) return String(rule.rule_id)
    } catch { /* keep looking */ }
  }
  return 'dnd2024_srd'
}
function projectLanguage(): string {
  try {
    const manifest = JSON.parse(project.value?.files['plugin.json'] || '{}') as { default_locale?: unknown }
    return String(manifest.default_locale || 'zh-CN')
  } catch { return 'zh-CN' }
}
async function openCreateHandoff(moduleId: string, adventureId: string) {
  if (!project.value) return
  await router.push({
    name: 'create',
    query: { module_id: moduleId, adventure_id: adventureId, return_to: 'studio', studio: project.value.id },
  })
}
async function startPlaytest() {
  if (!project.value || playtestRunning.value) return
  playtestRunning.value = true
  error.value = ''
  notice.value = ''
  try {
    const r = await creatorApi.playtest(project.value.id, project.value.revision, projectRuleId(), projectLanguage())
    if (r.ok && r.game_key) {
      notice.value = zh.value ? '试玩局已创建，正在进入游戏…' : 'Playtest game created; entering…'
      await router.push({ name: 'play', query: { game: r.game_key } })
      return
    }
    if (r.error_code === 'playtest_unsupported') {
      // No quick character preset for this rule: hand off to the create wizard
      // with the pack preselected instead of guessing a character sheet.
      const installed = await creatorApi.install(project.value.id, project.value.revision)
      const pack = installed.install || {}
      const moduleId = pack.id || ''
      if (!installed.ok || pack.ok === false || !moduleId) {
        throw new Error(pack.error || installed.error || (zh.value ? '安装失败' : 'Install failed'))
      }
      if ((pack as { enabled?: boolean }).enabled !== true) await pluginApi.setRunning(moduleId, true)
      const detail = await moduleApi.detail(moduleId)
      const adventures = detail.module?.adventures || []
      if (!adventures.length) {
        notice.value = zh.value
          ? '这个包没有冒险可试玩（规则/工具包请到「内容包」查看资源）。'
          : 'This pack has no adventure to play (open Content packages for rules/tools).'
        return
      }
      notice.value = zh.value ? '该规则需要先建角色，已转到创建向导。' : 'This rule needs a character; opening game setup.'
      await openCreateHandoff(moduleId, adventures[0].adventure_id)
      return
    }
    throw new Error(r.error || (r.errors || [])[0] || (zh.value ? '试玩失败' : 'Playtest failed'))
  } catch (e) {
    error.value = String(e)
  } finally {
    playtestRunning.value = false
  }
}

const manuscriptUndoTo = computed(() => project.value?.undo?.to_revision ?? null)
async function undoManuscriptRun() {
  if (!project.value || projectAction.value) return
  const target = project.value.undo?.to_revision
  if (typeof target !== 'number') return
  if (!(await confirm({ content: zh.value ? `撤销本轮改动，回到 r${target}？` : `Undo this run and go back to r${target}?` }))) return
  projectAction.value = 'save'
  try {
    const r = await creatorApi.undo(project.value.id, project.value.revision, target)
    project.value = r.project; manuscriptDiff.value = {}; void loadCompile()
  } catch (e) { error.value = String(e) }
  finally { projectAction.value = '' }
}

async function reloadProject(changedPaths: string[] = []) {
  if (!project.value) return
  const previous = { ...project.value.files }
  try {
    const r = await creatorApi.read(project.value.id)
    project.value = r.project
    void loadCompile()
    const detectedChanged = changedPaths.length
      ? changedPaths
      : Object.keys({ ...previous, ...r.project.files }).filter(path => previous[path] !== r.project.files[path])
    const diffs: Record<string, ManuscriptDiff> = {}
    for (const path of detectedChanged) {
      if (!path.startsWith('manuscript/')) continue
      const after = r.project.files[path]
      if (after === undefined || after === previous[path]) continue
      const lines = diffLines(previous[path] ?? '', after)
      diffs[path] = { path, lines, ...summarize(lines) }
    }
    manuscriptDiff.value = diffs
    if (detectedChanged.length || r.project.revision !== (pendingAgentUpdate.value?.revision ?? -1)) {
      pendingAgentUpdate.value = { revision: r.project.revision, paths: detectedChanged }
    }
  } catch { /* keep state */ }
}

function openAgentUpdatedPath() {
  if (!project.value || !pendingAgentUpdate.value) return
  const target = pendingAgentUpdate.value.paths.find(path => project.value?.files[path] !== undefined)
  if (target) void selectPath(target)
  previewRefreshToken.value += 1
  pendingAgentUpdate.value = null
}

function refreshActivePreview() {
  previewRefreshToken.value += 1
  void loadCompile()
  pendingAgentUpdate.value = null
}

async function load() {
  if (!projectId.value) return
  loading.value = true; error.value = ''
  pendingAgentUpdate.value = null
  manuscriptDiff.value = {}
  try {
    const r = await creatorApi.read(projectId.value)
    project.value = r.project
    void loadCompile()
    selection.value = defaultSelection(buildNav(r.project.files || {}, detectProjectKind(r.project.files || {}), zh.value))
  } catch (e) { error.value = String(e) }
  finally { loading.value = false }
}

onMounted(() => {
  void load()
  document.addEventListener('click', onDocumentClick)
  document.addEventListener('keydown', onDocumentKeydown)
})
onBeforeUnmount(() => {
  document.removeEventListener('click', onDocumentClick)
  document.removeEventListener('keydown', onDocumentKeydown)
})
watch(projectId, load)
</script>

<template>
  <div class="wb-view">
    <header class="wb-top">
      <button type="button" class="wb-icon" :title="zh ? '返回' : 'Back'" @click="router.push({ name: 'creator' })">←</button>
      <button type="button" class="wb-icon wb-narrow" :title="zh ? '目录' : 'Menu'" @click="navOpen = !navOpen">☰</button>
      <div class="wb-name">
        <strong>{{ project?.name || '…' }}</strong>
        <span class="wb-kind">{{ kindLabel }}</span>
        <span v-if="project" class="wb-rev">r{{ project.revision }}</span>
      </div>
      <span class="wb-spacer"></span>
      <button type="button" class="wb-btn" :disabled="projectAction === 'delete'" @click="installLocal">{{ zh ? '安装到本机' : 'Install locally' }}</button>
      <button type="button" class="wb-btn wb-playtest" :disabled="playtestRunning || projectAction === 'delete'" @click="startPlaytest">{{ playtestRunning ? (zh ? '准备中…' : 'Preparing…') : (zh ? '试玩' : 'Playtest') }}</button>
      <div class="wb-publish-wrap">
        <NButton type="primary" size="small" @click="publishOpen ? publishOpen = false : runPublish()">{{ t('creatorPublishAction') }}</NButton>
        <div v-if="publishOpen" class="wb-pop">
          <strong>{{ t('creatorPublishAction') }}</strong>
          <div class="wb-steps">
            <div class="wb-step" :class="`is-${publishValidate}`"><i>{{ publishValidate === 'ok' ? '✓' : publishValidate === 'fail' ? '✗' : publishValidate === 'running' ? '…' : '①' }}</i>{{ t('creatorPublishValidate') }}</div>
            <div class="wb-step" :class="`is-${publishBuild}`"><i>{{ publishBuild === 'ok' ? '✓' : publishBuild === 'fail' ? '✗' : publishBuild === 'running' ? '…' : '②' }}</i>{{ t('creatorPublishBuild') }}</div>
            <div class="wb-step" :class="`is-${publishSubmit}`"><i>{{ publishSubmit === 'ok' ? '✓' : publishSubmit === 'fail' ? '✗' : publishSubmit === 'running' ? '…' : '③' }}</i>{{ t('creatorPublishSubmission') }}</div>
          </div>
          <SubmissionWizard v-if="publishSubmit === 'ok'" :plugin-id="submissionPluginId || project?.id || ''" :version="submissionVersion || '1.0'" :file-name="builtFileName || ''" />
          <div v-if="publishErrors.length" class="wb-errors">
            <div v-for="(diag, i) in displayedPublishDiagnostics" :key="i" class="wb-diag-row">
              <p class="error-text">{{ diag.message }}</p>
              <button
                v-if="diag.fix_action === 'create_empty_config_schema'"
                type="button"
                class="wb-diag-btn"
                data-testid="wb-fix-config-schema"
                :disabled="projectAction === 'save'"
                @click="applyDiagnosticFix(diag)"
              >{{ syncCopy.createMissingFile(diag.target_path || 'config.schema.json') }}</button>
            </div>
          </div>
          <div class="wb-pop-foot">
            <button
              v-if="publishErrors.length"
              type="button"
              class="wb-btn"
              data-testid="wb-send-errors-ai"
              @click="sendDiagnosticsToAi(displayedPublishDiagnostics)"
            >{{ syncCopy.askAiToFix }}</button>
            <button v-if="publishValidate === 'fail' || publishBuild === 'fail' || publishSubmit === 'fail'" type="button" class="wb-btn" @click="runPublish">{{ zh ? '重试' : 'Retry' }}</button>
            <NButton v-if="publishSubmit === 'ok'" size="small" secondary @click="publishOpen = false">{{ t('creatorPublishDone') }}</NButton>
          </div>
        </div>
      </div>
      <div class="wb-menu-wrap">
        <button type="button" class="wb-icon" :title="zh ? '更多' : 'More'" @click="menuOpen = !menuOpen; publishOpen = false">⋯</button>
        <div v-if="menuOpen" class="wb-menu">
          <button type="button" @click="menuOpen = false; runValidate()">{{ zh ? '预检' : 'Validate' }}</button>
          <button type="button" class="danger" :disabled="projectAction === 'delete'" @click="menuOpen = false; deleteProject()">{{ copy.projectDelete }}</button>
        </div>
      </div>
      <button type="button" class="wb-icon wb-narrow" :title="zh ? 'AI 助手' : 'AI'" @click="aiCollapsed = !aiCollapsed">✦</button>
    </header>

    <div v-if="run.active" class="wb-progress" role="status" aria-live="polite">
      <span class="wb-progress-label">{{ run.label }}</span>
      <div class="wb-progress-track"><div class="wb-progress-fill" :class="{ paused: run.paused }" :style="{ width: `${run.percent}%` }"></div></div>
      <span v-if="run.meta" class="wb-progress-meta">{{ run.meta }}</span>
    </div>
    <div v-if="error" class="wb-error-bar" role="alert">
      <p class="error-text wb-error">{{ error }}</p>
      <div v-if="validateDiagnostics.length" class="wb-error-actions">
        <button
          v-for="(diag, i) in validateDiagnostics.filter(d => d.fix_action === 'create_empty_config_schema')"
          :key="`fix-${i}`"
          type="button"
          class="wb-diag-btn"
          data-testid="wb-fix-config-schema"
          :disabled="projectAction === 'save'"
          @click="applyDiagnosticFix(diag)"
        >{{ syncCopy.createMissingFile(diag.target_path || 'config.schema.json') }}</button>
        <button
          type="button"
          class="wb-btn"
          data-testid="wb-send-errors-ai"
          @click="sendDiagnosticsToAi(validateDiagnostics)"
        >{{ syncCopy.askAiToFix }}</button>
      </div>
    </div>
    <p v-else-if="notice" class="wb-notice" role="status">{{ notice }}</p>
    <div v-if="pendingAgentUpdate" class="wb-agent-update" role="status" data-testid="creator-agent-update-banner">
      <span>
        {{ syncCopy.agentUpdatedSummary(pendingAgentUpdate.revision, pendingAgentUpdate.paths) }}
      </span>
      <button v-if="pendingAgentUpdate.paths.length" type="button" class="wb-btn wb-playtest" data-testid="creator-agent-view-changes" @click="openAgentUpdatedPath">
        {{ syncCopy.viewAndRefreshPreview }}
      </button>
      <button type="button" class="wb-btn" data-testid="creator-agent-refresh-preview" @click="refreshActivePreview">
        {{ syncCopy.refreshPreview }}
      </button>
      <button type="button" class="wb-btn" @click="pendingAgentUpdate = null">
        {{ syncCopy.dismiss }}
      </button>
    </div>
    <div v-if="loading" class="wb-loading muted">{{ t('modulesLoading') }}</div>

    <div v-else-if="project" ref="bodyEl" class="wb-body" :class="{ 'nav-open': navOpen, 'ai-collapsed': aiCollapsed, 'is-resizing': Boolean(draggingPane) }">
      <div v-if="navOpen" class="wb-backdrop" @click="navOpen = false"></div>
      <nav class="wb-life" role="group" :aria-label="syncCopy.creationFlowLabel">
        <button
          v-for="phase in lifecycle"
          :key="phase.key"
          type="button"
          :class="['wb-life-chip', 'is-' + phase.state, { active: activePhase === phase.key }]"
          :title="phase.label"
          @click="goPhase(phase.key)"
        >
          <span class="wb-life-icon" aria-hidden="true">{{ phase.icon }}<span class="wb-life-dot"></span></span>
          <span class="wb-life-label">{{ phase.label }}</span>
        </button>
      </nav>
      <aside class="wb-nav" :style="{ width: `${navWidth}px` }" :aria-label="zh ? '目录' : 'Navigation'">
        <div class="wb-nav-head">
          <strong>{{ zh ? '目录' : 'Contents' }}</strong>
          <div ref="createMenuWrapEl" class="wb-nav-create-wrap">
            <button type="button" class="wb-nav-add" data-testid="wb-new-manuscript" :title="editorCopy.newManuscriptTitle" @click="quickCreateFile('manuscript')">+ {{ editorCopy.newManuscriptShort }}</button>
            <button type="button" class="wb-nav-add" data-testid="wb-new-asset-toggle" :title="editorCopy.newAssetTitle" @click="createMenuOpen = !createMenuOpen">+ {{ editorCopy.newAssetShort }}</button>
            <div v-if="createMenuOpen" class="wb-nav-create-menu" data-testid="wb-new-asset-menu">
              <button type="button" data-create="npc" @click="quickCreateFile('npc')">{{ editorCopy.newNpc }}</button>
              <button type="button" data-create="location" @click="quickCreateFile('location')">{{ editorCopy.newLocation }}</button>
              <button type="button" data-create="encounter" @click="quickCreateFile('encounter')">{{ editorCopy.newEncounter }}</button>
              <button type="button" data-create="item" @click="quickCreateFile('item')">{{ editorCopy.newItem }}</button>
            </div>
          </div>
        </div>
        <input v-model="navSearch" class="wb-search" type="search" :placeholder="zh ? '搜索稿件或文件…' : 'Search…'" :aria-label="zh ? '搜索目录' : 'Search navigation'">
        <div class="wb-tree">
          <button type="button" :class="['wb-row', { active: selection?.view === 'overview' }]" @click="selectItem({ id: 'overview', label: zh ? '总览' : 'Overview', view: 'overview' })">▦ {{ zh ? '总览' : 'Overview' }}</button>
          <template v-for="group in filteredGroups" :key="group.id">
            <button type="button" class="wb-group" :aria-expanded="isGroupOpen(group.id)" @click="toggleGroup(group.id)"><span class="wb-chev" :class="{ closed: !isGroupOpen(group.id) }">⌄</span>{{ group.label }}<span class="wb-count">{{ group.items.length }}</span></button>
            <template v-if="isGroupOpen(group.id)">
              <div v-for="item in group.items" :key="item.id" class="wb-row-wrap">
                <button type="button" :class="['wb-row', { active: selection?.id === item.id }]" @click="selectItem(item)">{{ item.label }}</button>
                <div v-if="item.path && item.path !== 'plugin.json'" class="wb-row-ops">
                  <button type="button" class="wb-row-op" data-testid="wb-rename-file" :title="editorCopy.renameLabel" @click.stop="renameFile(item.path)">✎</button>
                  <button type="button" class="wb-row-op danger" data-testid="wb-delete-file" :title="editorCopy.deleteLabel" @click.stop="deleteFile(item.path)">×</button>
                </div>
              </div>
            </template>
          </template>
        </div>
      </aside>
      <div
        class="wb-splitter"
        :class="{ active: draggingPane === 'nav' }"
        data-testid="wb-splitter-nav"
        role="separator"
        tabindex="0"
        aria-orientation="vertical"
        :aria-valuemin="MIN_NAV_WIDTH"
        :aria-valuemax="MAX_NAV_WIDTH"
        :aria-valuenow="navWidth"
        :title="syncCopy.resizeNavHint"
        @pointerdown="startPaneResize('nav', $event)"
        @dblclick="resetPaneWidth('nav')"
        @keydown="onSplitterKeydown('nav', $event)"
      />

      <main class="wb-center">
        <ManuscriptWorkspace
          v-if="selection?.view === 'manuscript' && hasManuscript"
          ref="manuscriptRef"
          :files="project.files" :revision="project.revision" :busy="projectAction === 'save'"
          :diffs="manuscriptDiff" :references="manuscriptReferences" :undo-to="manuscriptUndoTo"
          :refresh-token="previewRefreshToken"
          hide-tree :active-path="selection.path"
          @save="saveFileContent" @delete="deleteFile" @undo="undoManuscriptRun" @dismiss-diff="manuscriptDiff = {}"
          @update:active-path="selectPath($event, { force: true })"
        />
        <CenterViews
          v-else
          ref="centerRef"
          :files="project.files" :kind="projectKind" :zh="zh" :view="selection?.view || 'overview'"
          :path="selection?.path" :revision="project.revision" :busy="projectAction === 'save'"
          :structure="adventureStructure" :refresh-token="previewRefreshToken"
          @save="saveFileContent" @remove="deleteFile" @select="selectPath" @source="openSource" @form="backToForm" @create-sub="createSub" @import-files="importFiles" :has-structured-form="!!structuredForPath"
        />
      </main>

      <div
        v-if="!aiCollapsed"
        class="wb-splitter"
        :class="{ active: draggingPane === 'ai' }"
        data-testid="wb-splitter-ai"
        role="separator"
        tabindex="0"
        aria-orientation="vertical"
        :aria-valuemin="MIN_AI_WIDTH"
        :aria-valuemax="MAX_AI_WIDTH"
        :aria-valuenow="aiWidth"
        :title="syncCopy.resizeAiHint"
        @pointerdown="startPaneResize('ai', $event)"
        @dblclick="resetPaneWidth('ai')"
        @keydown="onSplitterKeydown('ai', $event)"
      />
      <aside v-if="!aiCollapsed" class="wb-ai" :style="{ width: `${aiWidth}px` }" :aria-label="zh ? 'AI 助手' : 'AI assistant'">
        <CreatorAssistantPanel
          ref="assistantRef"
          :project-id="project.id" :project-name="project.name" :project-revision="project.revision"
          :project-kind="projectKind" :show-project-actions="false" :expanded="false" :wide="false"
          :initial-prompt="initialPrompt"
          @close="aiCollapsed = true" @toggle-expanded="aiCollapsed = false"
          @files-changed="reloadProject" @task="agentTask = $event"
        />
      </aside>
      <button v-else type="button" class="wb-ai-edge" :aria-label="zh ? '展开 AI 助手' : 'Expand AI'" @click="aiCollapsed = false">
        <span class="wb-edge-icon">✦</span><span class="wb-edge-label">{{ zh ? 'AI 助手' : 'AI' }}</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.wb-view { display: flex; flex-direction: column; height: 100%; min-height: 0; overflow: hidden; background: var(--df-canvas); }
.wb-top { flex: none; display: flex; align-items: center; gap: 8px; padding: 8px 12px; border-bottom: 1px solid var(--df-border-soft); background: var(--df-surface-1); position: sticky; top: 0; z-index: 20; box-shadow: 0 1px 0 var(--df-border-soft), 0 4px 12px rgba(0,0,0,.06); }
.wb-icon { display: inline-grid; place-items: center; width: 32px; height: 32px; border: 0; border-radius: 8px; background: transparent; color: var(--df-text-muted); font-size: 15px; cursor: pointer; flex: none; }
.wb-icon:hover { color: var(--df-text); background: var(--df-surface-2); }
.wb-narrow { display: none; }
.wb-name { display: flex; align-items: baseline; gap: 6px; min-width: 0; }
.wb-name strong { font-size: 14px; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 220px; }
.wb-kind { font-size: 11px; color: var(--df-interactive-strong); background: color-mix(in srgb, var(--df-interactive) 12%, transparent); border: 1px solid color-mix(in srgb, var(--df-interactive) 40%, var(--df-border-soft)); padding: 1px 7px; border-radius: 999px; flex: none; }
.wb-rev { font-size: 11px; color: var(--df-text-muted); flex: none; }
.wb-stages { display: flex; align-items: center; gap: 6px; margin-left: 6px; }
.wb-stage { font-size: 11px; color: var(--df-text-muted); white-space: nowrap; }
.wb-stage.done { color: var(--df-success-strong, var(--df-interactive-strong)); }
.wb-stage.active { color: var(--df-interactive-strong); font-weight: 700; }
.wb-spacer { flex: 1; }
.wb-btn { padding: 5px 12px; border: 1px solid var(--df-border-soft); border-radius: 8px; background: transparent; color: var(--df-text-secondary); font: inherit; font-size: 12px; cursor: pointer; white-space: nowrap; }
.wb-btn:hover { color: var(--df-text); border-color: var(--df-interactive); }
.wb-playtest { border-color: color-mix(in srgb, var(--df-interactive) 55%, var(--df-border-soft)); color: var(--df-interactive-strong); font-weight: 700; }
.wb-playtest:hover { background: color-mix(in srgb, var(--df-interactive) 10%, transparent); }
.wb-publish-wrap, .wb-menu-wrap { position: relative; }
.wb-pop { position: absolute; top: calc(100% + 8px); right: 0; z-index: 200; width: min(400px, calc(100vw - 2rem)); padding: 12px; border: 1px solid color-mix(in srgb, var(--df-interactive) 40%, var(--df-border-soft)); border-radius: 12px; background: var(--df-surface-1); box-shadow: 0 8px 32px rgba(0,0,0,.2); display: grid; gap: 8px; }
.wb-pop strong { font-size: 13px; }
.wb-steps { display: grid; gap: 6px; }
.wb-step { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--df-text-secondary); }
.wb-step i { width: 18px; height: 18px; display: grid; place-items: center; border-radius: 50%; background: var(--df-surface-2); font-style: normal; font-size: 11px; flex: none; }
.wb-step.is-ok i { background: var(--df-success, #4caf50); color: #fff; }
.wb-step.is-fail i { background: var(--df-danger); color: #fff; }
.wb-step.is-running i { background: var(--df-interactive); color: #fff; }
.wb-errors { display: grid; gap: 6px; }
.wb-errors p { margin: 0; font-size: 12px; }
.wb-diag-row { display: grid; gap: 5px; }
.wb-diag-btn { justify-self: start; padding: 4px 10px; border: 1px solid color-mix(in srgb, var(--df-interactive) 55%, var(--df-border-soft)); border-radius: 7px; background: color-mix(in srgb, var(--df-interactive) 12%, transparent); color: var(--df-interactive-strong); font: inherit; font-size: 12px; font-weight: 600; cursor: pointer; }
.wb-diag-btn:hover { background: color-mix(in srgb, var(--df-interactive) 20%, transparent); }
.wb-error-bar { flex: none; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; padding: 6px 12px; border-bottom: 1px solid color-mix(in srgb, var(--df-danger) 30%, var(--df-border-soft)); background: color-mix(in srgb, var(--df-danger) 7%, var(--df-surface-1)); }
.wb-error-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.wb-pop-foot { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.wb-menu { position: absolute; top: calc(100% + 8px); right: 0; z-index: 200; width: 180px; padding: 6px; border: 1px solid var(--df-border-soft); border-radius: 10px; background: var(--df-surface-1); box-shadow: 0 8px 32px rgba(0,0,0,.2); display: grid; gap: 2px; }
.wb-menu button { padding: 8px 10px; border: 0; border-radius: 7px; background: none; color: var(--df-text-secondary); font: inherit; font-size: 12px; text-align: left; cursor: pointer; }
.wb-menu button:hover { background: var(--df-surface-2); color: var(--df-text); }
.wb-menu button.danger { color: var(--df-danger-strong); }
.wb-progress { flex: none; display: flex; align-items: center; gap: 8px; padding: 5px 12px; border-bottom: 1px solid var(--df-border-soft); background: var(--df-surface-1); font-size: 12px; color: var(--df-text-muted); }
.wb-life { flex: none; width: 56px; display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 10px 4px; border-right: 1px solid var(--df-border-soft); background: var(--df-surface-1); }
.wb-life-chip { position: relative; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px; width: 46px; min-height: 46px; padding: 5px 2px; border: 1px solid transparent; border-radius: 10px; background: transparent; color: var(--df-text-muted); font: inherit; font-size: 10px; cursor: pointer; transition: color .14s ease, background .14s ease, border-color .14s ease; }
.wb-life-chip:hover { color: var(--df-text); background: var(--df-surface-2); }
.wb-life-chip.active { color: var(--df-interactive-strong); border-color: color-mix(in srgb, var(--df-interactive) 42%, var(--df-border-soft)); background: color-mix(in srgb, var(--df-interactive) 12%, transparent); font-weight: 700; }
.wb-life-icon { position: relative; font-size: 15px; line-height: 1; }
.wb-life-label { line-height: 1.1; white-space: nowrap; }
.wb-life-dot { display: inline-block; position: absolute; top: -2px; right: -6px; width: 6px; height: 6px; border-radius: 50%; background: var(--df-border-soft); }
.wb-life-chip.is-done .wb-life-dot { background: var(--df-success-strong, #2e7d32); }
.wb-life-chip.is-opt .wb-life-dot { border: 1px dashed var(--df-text-muted); background: transparent; }
.wb-life-chip.is-todo .wb-life-dot { background: var(--df-border-soft); }
.wb-progress-label { font-weight: 600; color: var(--df-text); white-space: nowrap; }
.wb-progress-track { flex: 1; height: 4px; border-radius: 999px; background: var(--df-surface-2); overflow: hidden; }
.wb-progress-fill { height: 100%; background: var(--df-interactive); transition: width .3s ease; }
.wb-progress-fill.paused { background: var(--df-warning, #e0a34a); }
.wb-error { padding: 0; margin: 0; font-size: 12px; }
.wb-notice { padding: 6px 12px; margin: 0; font-size: 12px; color: var(--df-success-strong, var(--df-interactive-strong)); }
.wb-agent-update { flex: none; display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 6px 12px; border-bottom: 1px solid color-mix(in srgb, var(--df-interactive) 35%, var(--df-border-soft)); background: color-mix(in srgb, var(--df-interactive) 10%, var(--df-surface-1)); font-size: 12px; color: var(--df-text); }
.wb-agent-update span { flex: 1; min-width: 180px; }
.wb-loading { padding: 2rem; }
.wb-body { flex: 1; min-height: 0; display: flex; position: relative; }
.wb-body.is-resizing { user-select: none; cursor: col-resize; }
.wb-nav { flex: none; width: 232px; display: flex; flex-direction: column; background: var(--df-surface-1); min-height: 0; }
.wb-splitter { flex: none; width: 5px; cursor: col-resize; background: transparent; border-left: 1px solid var(--df-border-soft); position: relative; transition: background .12s ease; }
.wb-splitter:hover, .wb-splitter.active { background: color-mix(in srgb, var(--df-interactive) 36%, transparent); border-left-color: var(--df-interactive); }
.wb-nav-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 10px 10px 6px 12px; position: relative; }
.wb-nav-head strong { font-size: 12px; font-weight: 600; color: var(--df-text-muted); }
.wb-nav-create-wrap { display: flex; align-items: center; gap: 4px; position: relative; }
.wb-nav-add { padding: 2px 7px; border: 1px solid var(--df-border-soft); border-radius: 6px; background: var(--df-surface-2); color: var(--df-text-secondary); font: inherit; font-size: 11px; cursor: pointer; }
.wb-nav-add:hover { border-color: var(--df-interactive); color: var(--df-text); }
.wb-nav-create-menu { position: absolute; top: calc(100% + 4px); right: 0; z-index: 50; min-width: 128px; padding: 4px; border: 1px solid var(--df-border-soft); border-radius: 8px; background: var(--df-surface-1); box-shadow: 0 8px 24px rgba(0,0,0,.22); display: grid; gap: 2px; }
.wb-nav-create-menu button { padding: 6px 8px; border: 0; border-radius: 6px; background: transparent; color: var(--df-text-secondary); font: inherit; font-size: 12px; text-align: left; cursor: pointer; }
.wb-nav-create-menu button:hover { background: var(--df-surface-2); color: var(--df-text); }
.wb-row-wrap { position: relative; display: flex; align-items: center; }
.wb-row-wrap .wb-row { padding-right: 44px; }
.wb-row-ops { position: absolute; right: 4px; display: none; align-items: center; gap: 2px; }
.wb-row-wrap:hover .wb-row-ops, .wb-row-wrap:focus-within .wb-row-ops { display: inline-flex; }
.wb-row-op { width: 20px; height: 20px; display: inline-grid; place-items: center; border: 0; border-radius: 5px; background: transparent; color: var(--df-text-muted); font-size: 12px; cursor: pointer; }
.wb-row-op:hover { background: var(--df-surface-2); color: var(--df-text); }
.wb-row-op.danger:hover { color: var(--df-danger-strong); }
.wb-search { margin: 0 10px 8px; height: 32px; padding: 0 10px; border: 1px solid var(--df-border-soft); border-radius: 8px; background: var(--df-surface-2); color: var(--df-text); font: inherit; font-size: 12px; width: calc(100% - 20px); box-sizing: border-box; }
.wb-tree { flex: 1; min-height: 0; overflow-y: auto; padding: 0 8px 10px; }
.wb-row { display: flex; align-items: center; gap: 7px; width: 100%; min-height: 32px; padding: 4px 8px; border: 0; border-radius: 8px; background: transparent; color: var(--df-text-secondary); font: inherit; font-size: 12px; text-align: left; cursor: pointer; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.wb-row:hover { background: var(--df-surface-2); color: var(--df-text); }
.wb-row.active { background: color-mix(in srgb, var(--df-interactive) 12%, transparent); color: var(--df-interactive-strong); }
.wb-group { display: flex; align-items: center; gap: 5px; width: 100%; padding: 8px 8px 3px; border: 0; background: none; color: var(--df-text-muted); font: inherit; font-size: 11px; letter-spacing: .04em; cursor: pointer; text-align: left; }
.wb-chev { transition: transform .12s; display: inline-block; }
.wb-chev.closed { transform: rotate(-90deg); }
.wb-count { margin-left: auto; font-size: 11px; color: var(--df-text-muted); }
.wb-center { flex: 1; min-width: 0; display: flex; flex-direction: column; background: var(--df-canvas); }
.wb-ai { flex: none; width: 360px; display: flex; flex-direction: column; background: var(--df-surface-1); min-height: 0; }
.wb-ai-edge { flex: none; width: 44px; display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 12px 0; border: 0; border-left: 1px solid var(--df-border-soft); background: var(--df-surface-1); color: var(--df-text-muted); cursor: pointer; }
.wb-ai-edge:hover { color: var(--df-interactive-strong); }
.wb-edge-label { writing-mode: vertical-rl; font-size: 11px; letter-spacing: .1em; }
.wb-backdrop { display: none; }
@media (max-width: 900px) {
  .wb-stages { display: none; }
  .wb-narrow { display: inline-grid; }
  .wb-body { flex-direction: column; }
  .wb-life { width: 100%; flex-direction: row; justify-content: flex-start; overflow-x: auto; padding: 6px 10px; border-right: 0; border-bottom: 1px solid var(--df-border-soft); }
  .wb-life-chip { width: auto; min-height: 30px; flex-direction: row; gap: 5px; padding: 4px 10px; font-size: 12px; }
  .wb-life-dot { position: static; margin-left: 2px; }
  .wb-splitter { display: none; }
  .wb-nav { position: absolute; left: 0; top: 0; bottom: 0; z-index: 30; width: min(280px, 84%) !important; transform: translateX(-105%); transition: transform .15s; box-shadow: 8px 0 24px rgba(0,0,0,.3); }
  .wb-body.nav-open .wb-nav { transform: none; }
  .wb-ai { position: absolute; right: 0; top: 0; bottom: 0; z-index: 30; width: min(340px, 92%) !important; box-shadow: -8px 0 24px rgba(0,0,0,.3); }
  .wb-body.ai-collapsed .wb-ai { display: none; }
  .wb-ai-edge { display: none; }
  .wb-backdrop { display: block; position: absolute; inset: 0; z-index: 20; background: rgba(0,0,0,.4); }
}
</style>
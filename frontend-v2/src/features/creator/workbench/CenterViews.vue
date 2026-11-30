<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { NButton } from 'naive-ui'
import { computeContentOverview } from '../contentOverview'
import { manuscriptPaths, parseSections } from '../manuscript/structure'
import { renderSafeMarkdown } from '@/utils/markdown'
import type { CreatorAdventureStructure } from '@/api/creator'
import type { NavView } from './nav'
import type { SchemaDescriptor } from './schema'
import { descriptorFromValue } from './derive'
import SchemaForm from './SchemaForm.vue'

const props = defineProps<{
  files: Record<string, string>
  kind: string
  zh: boolean
  view: NavView
  path?: string
  revision: number
  busy?: boolean
  structure?: CreatorAdventureStructure[]
  hasStructuredForm?: boolean
}>()
const emit = defineEmits<{
  save: [path: string, content: string]
  remove: [path: string]
  select: [path: string]
  source: [path: string]
  form: []
  'create-sub': [kind: 'rule' | 'gameplay' | 'toolkit']
}>()

const overview = computed(() => computeContentOverview(props.files, props.kind, props.zh))

// ── Source editor ───────────────────────────────────────────
const advanced = ref(false)
const draft = ref('')
watch(() => props.path, () => { advanced.value = false; draft.value = props.path ? (props.files[props.path] || '') : '' }, { immediate: true })
function startAdvanced() { draft.value = props.path ? (props.files[props.path] || '') : ''; advanced.value = true }
function saveSource() { if (props.path) emit('save', props.path, draft.value) }

// ── Adventure structure: prefer the compiled graph, fall back to headings ──
const structure = computed(() => {
  if (props.structure && props.structure.length) {
    return props.structure.map(entry => ({
      path: entry.path,
      title: entry.title || entry.path,
      chapters: entry.chapters.map(chapter => ({
        title: chapter.name || (props.zh ? '未命名章节' : 'Untitled'),
        scenes: chapter.scenes.map(scene => ({ name: scene.name || scene.id, to: (scene.transitions || []).map(tr => tr.to) })),
      })),
    }))
  }
  return manuscriptPaths(props.files).map(path => {
    const sections = parseSections(props.files[path] || '')
    const title = sections.find(section => section.level === 1)?.title || path
    const chapters = sections.filter(section => section.level === 2).map(chapter => ({
      title: chapter.title,
      scenes: sections.filter(section => section.level >= 3 && section.start > chapter.start && section.start < chapter.end).map(scene => ({ name: scene.title, to: [] as string[] })),
    }))
    return { path, title, chapters }
  })
})

// ── Rule form (editable, schema-driven) ─────────────────────
const ruleState = ref<Record<string, unknown>>({})
const ruleValid = ref(true)
watch([() => props.path, () => props.view], () => {
  if (props.view !== 'rule') return
  try {
    ruleState.value = props.path ? JSON.parse(props.files[props.path] || '{}') : {}
    ruleValid.value = true
  } catch {
    ruleState.value = {}
    ruleValid.value = false
  }
}, { immediate: true })
const ruleDescriptor = computed<SchemaDescriptor>(() => ({
  fields: [
    { path: 'dice_system', label: props.zh ? '骰制' : 'Dice system', type: 'text', placeholder: 'd20' },
    { path: 'attribute_points', label: props.zh ? '点数池' : 'Point pool', type: 'number', min: 0 },
    { path: 'hp_formula', label: props.zh ? '生命公式' : 'HP formula', type: 'text', placeholder: '10 + CON' },
    { path: 'combat_model', label: props.zh ? '战斗模型' : 'Combat model', type: 'text', placeholder: 'hp_based' },
    { path: 'check_mechanic.dice', label: props.zh ? '检定骰' : 'Check dice', type: 'text', placeholder: 'd20' },
    { path: 'check_mechanic.comparison', label: props.zh ? '比较方式' : 'Comparison', type: 'text', placeholder: 'roll_plus_modifier_gte_target' },
    { path: 'check_mechanic.critical.success', label: props.zh ? '大成功阈值' : 'Crit success', type: 'number' },
    { path: 'check_mechanic.critical.failure', label: props.zh ? '大失败阈值' : 'Crit failure', type: 'number' },
    { path: 'max_check_dc', label: props.zh ? '最大 DC' : 'Max DC', type: 'number' },
  ],
  lists: [
    {
      path: 'attributes', label: props.zh ? '属性' : 'Attributes',
      keyOf: (item, index) => String(item.key ?? index), blank: () => ({ key: '', name: '', min: 1, max: 20 }),
      fields: [
        { path: 'key', label: props.zh ? '键' : 'Key', type: 'text' },
        { path: 'name', label: props.zh ? '名称' : 'Name', type: 'text' },
        { path: 'min', label: props.zh ? '最小' : 'Min', type: 'number' },
        { path: 'max', label: props.zh ? '最大' : 'Max', type: 'number' },
      ],
    },
    {
      path: 'skills', label: props.zh ? '技能' : 'Skills',
      keyOf: (item, index) => String(item.key ?? index), blank: () => ({ key: '', name: '' }),
      fields: [
        { path: 'key', label: props.zh ? '键' : 'Key', type: 'text' },
        { path: 'name', label: props.zh ? '名称' : 'Name', type: 'text' },
      ],
    },
  ],
}))
function saveRule() {
  if (props.path) emit('save', props.path, JSON.stringify(ruleState.value, null, 2))
}

// ── Entity form (npc / location / encounter) ────────────────
const entityState = ref<Record<string, unknown>>({})
const entityValid = ref(true)
watch([() => props.path, () => props.view], () => {
  if (props.view !== 'entity') return
  try {
    entityState.value = props.path ? JSON.parse(props.files[props.path] || '{}') : {}
    entityValid.value = true
  } catch {
    entityState.value = {}
    entityValid.value = false
  }
}, { immediate: true })
const entityDescriptor = computed<SchemaDescriptor>(() => descriptorFromValue(entityState.value, { zh: props.zh }))
function saveEntity() {
  if (props.path) emit('save', props.path, JSON.stringify(entityState.value, null, 2))
}

// ── Scenes (adventure graph nodes) ──────────────────────────
const scenesState = ref<Record<string, unknown>>({})
const scenesValid = ref(true)
watch([() => props.path, () => props.view], () => {
  if (props.view !== 'scenes') return
  try {
    scenesState.value = props.path ? JSON.parse(props.files[props.path] || '{}') : {}
    scenesValid.value = true
  } catch {
    scenesState.value = {}
    scenesValid.value = false
  }
}, { immediate: true })
const scenesDescriptor = computed<SchemaDescriptor>(() => ({
  fields: [{ path: 'name', label: props.zh ? '冒险名称' : 'Adventure name', type: 'text' }],
  lists: [{
    path: 'nodes', label: props.zh ? '场景节点' : 'Scene nodes',
    keyOf: (item, index) => String(item.id ?? index),
    blank: () => ({ id: `scene_${Math.random().toString(36).slice(2, 8)}`, type: 'scene', name: '', description: '', transitions: [] }),
    fields: [
      { path: 'name', label: props.zh ? '名称' : 'Name', type: 'text' },
      { path: 'description', label: props.zh ? '描述' : 'Description', type: 'text' },
    ],
  }],
}))
function saveScenes() {
  if (props.path) emit('save', props.path, JSON.stringify(scenesState.value, null, 2))
}

// ── Manifest (plugin.json) ──────────────────────────────────
const manifestState = ref<Record<string, unknown>>({})
const manifestValid = ref(true)
watch([() => props.path, () => props.view], () => {
  if (props.view !== 'manifest') return
  try {
    manifestState.value = props.path ? JSON.parse(props.files[props.path] || '{}') : {}
    manifestValid.value = true
  } catch {
    manifestState.value = {}
    manifestValid.value = false
  }
}, { immediate: true })
const manifestDescriptor = computed<SchemaDescriptor>(() => ({
  fields: [
    { path: 'name', label: props.zh ? '名称' : 'Name', type: 'text' },
    { path: 'version', label: props.zh ? '版本' : 'Version', type: 'text', placeholder: '0.1.0' },
    { path: 'description', label: props.zh ? '描述' : 'Description', type: 'text' },
  ],
  lists: [{
    path: 'rulebooks', label: props.zh ? '资料册（声明）' : 'Rulebooks (declared)',
    keyOf: (item, index) => String(item.id ?? index),
    blank: () => ({ id: '', title: '', audience: 'gm', path: '' }),
    fields: [
      { path: 'id', label: props.zh ? '标识' : 'ID', type: 'text' },
      { path: 'title', label: props.zh ? '标题' : 'Title', type: 'text' },
      { path: 'audience', label: props.zh ? '读者' : 'Audience', type: 'text', placeholder: 'gm / player' },
      { path: 'path', label: props.zh ? '文件路径' : 'Path', type: 'text' },
    ],
  }],
}))
function saveManifest() {
  if (props.path) emit('save', props.path, JSON.stringify(manifestState.value, null, 2))
}

// ── World book (lorebook-v3) ────────────────────────────────
const lorebookState = ref<Record<string, unknown>>({})
const lorebookValid = ref(true)
watch([() => props.path, () => props.view], () => {
  if (props.view !== 'lorebook') return
  try {
    lorebookState.value = props.path ? JSON.parse(props.files[props.path] || '{}') : {}
    lorebookValid.value = true
  } catch {
    lorebookState.value = {}
    lorebookValid.value = false
  }
}, { immediate: true })
const lorebookDescriptor = computed<SchemaDescriptor>(() => ({
  fields: [{ path: 'data.lorebook.name', label: props.zh ? '书名' : 'Book name', type: 'text' }],
  lists: [{
    path: 'data.lorebook.entries', label: props.zh ? '条目' : 'Entries',
    keyOf: (item, index) => String(item.id ?? item.name ?? index),
    blank: () => ({ id: `entry_${Math.random().toString(36).slice(2, 8)}`, name: '', content: '', keys: [] }),
    fields: [
      { path: 'name', label: props.zh ? '名称' : 'Name', type: 'text' },
      { path: 'content', label: props.zh ? '内容' : 'Content', type: 'textarea' },
      { path: 'keys', label: props.zh ? '关键词' : 'Keys', type: 'tags' },
    ],
  }],
}))
function saveLorebook() {
  if (props.path) emit('save', props.path, JSON.stringify(lorebookState.value, null, 2))
}

const hasRuleFiles = computed(() => Object.keys(props.files).some(path => /(^|\/)content\/rules\//.test(path)))
function firstRulePath(): string { return Object.keys(props.files).find(path => /(^|\/)content\/rules\//.test(path)) || '' }

// ── Gameplay contract checklist ─────────────────────────────
const contract = computed(() => {
  const has = (prefix: string) => Object.keys(props.files).some(path => path.startsWith(prefix))
  let manifest: Record<string, unknown> = {}
  try { manifest = JSON.parse(props.files['plugin.json'] || '{}') } catch { /* ignore */ }
  return [
    { label: props.zh ? '设计文档（docs/）' : 'Design docs (docs/)', done: has('docs/') },
    { label: 'TurnDriver', done: has('runtime/') && Object.keys(props.files).some(path => /turn/i.test(path)) },
    { label: props.zh ? '状态投影契约' : 'State projection', done: Object.keys(props.files).some(path => /projection/i.test(path)) },
    { label: props.zh ? '宿主注册' : 'Host registration', done: Boolean((manifest.capabilities as string[] | undefined)?.some(cap => cap.startsWith('gameplay.'))) },
    { label: props.zh ? '示例局自检' : 'Sample run self-check', done: Object.keys(props.files).some(path => /example|sample/i.test(path)) },
  ]
})

// ── Toolkit cards & permissions ─────────────────────────────
const manifest = computed(() => {
  try { return JSON.parse(props.files['plugin.json'] || '{}') as Record<string, unknown> } catch { return {} }
})
const tools = computed(() => ((manifest.value.capabilities as string[] | undefined) || []).filter(cap => cap.startsWith('tool.')))
const permissions = computed(() => ((manifest.value.permissions as string[] | undefined) || []))
const permDesc: Record<string, string> = {
  'process.spawn': '启动工具运行时进程', 'plugin.config': '读取插件配置',
  'plugin.data': '读写插件数据目录', 'tool.execute': '暴露工具给宿主调用',
}
const toolInput = ref('2d6+1')
const toolOut = ref<string[]>([])
function runTool() {
  const match = toolInput.value.trim().toLowerCase().match(/^(\d+)d(\d+)([+-]\d+)?$/)
  if (!match) { toolOut.value = ['骰式必须是 NdM 或 NdM+K，例如 2d6+1']; return }
  const count = parseInt(match[1], 10), sides = parseInt(match[2], 10), mod = parseInt(match[3] || '0', 10)
  if (count < 1 || count > 100 || sides < 2 || sides > 1000) { toolOut.value = ['骰子数量或面数超出范围']; return }
  const rolls: number[] = []; let total = mod
  for (let i = 0; i < count; i++) { const roll = 1 + Math.floor(Math.random() * sides); rolls.push(roll); total += roll }
  toolOut.value = [`${toolInput.value} = ${total}（${rolls.join(', ')}，修正 ${mod >= 0 ? '+' : ''}${mod}）`, ...toolOut.value].slice(0, 3)
}

function renderMd(text: string): string { return renderSafeMarkdown(text) }
</script>

<template>
  <!-- Overview -->
  <div v-if="view === 'overview'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? '内容总览' : 'Overview' }}</strong><span class="cw-meta">r{{ revision }}</span></div>
    <div class="cw-scroll"><div class="cw-wrap">
      <div v-if="overview" class="cw-stats">
        <div v-for="stat in overview.stats" :key="stat.label" class="cw-stat"><span>{{ stat.label }}</span><b>{{ stat.value }}</b></div>
      </div>
      <div v-if="overview" class="cw-hints">
        <div v-for="hint in overview.hints" :key="hint" class="cw-hint">💡 {{ hint }}</div>
      </div>
    </div></div>
  </div>

  <!-- Adventure structure -->
  <div v-else-if="view === 'structure'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? '冒险结构' : 'Adventure structure' }}</strong><span class="cw-tag plain">{{ zh ? '由稿件编译' : 'Compiled from manuscript' }}</span></div>
    <div class="cw-scroll"><div class="cw-wrap">
      <div v-for="file in structure" :key="file.path" class="cw-card">
        <div class="cw-cardhead"><strong>{{ file.title }}</strong><button type="button" class="cw-link" @click="emit('select', file.path)">{{ zh ? '看稿件' : 'View manuscript' }}</button></div>
        <div v-for="chapter in file.chapters" :key="chapter.title" class="cw-chapter">
          <div class="cw-chapter-title">{{ chapter.title }}</div>
          <div class="cw-scenes"><span v-for="(scene, i) in chapter.scenes" :key="scene.name + i" class="cw-scene">{{ i ? '→ ' : '' }}{{ scene.name }}</span></div>
        </div>
      </div>
      <p v-if="!structure.length" class="cw-empty">{{ zh ? '还没有稿件。' : 'No manuscript yet.' }}</p>
    </div></div>
  </div>

  <!-- Rule form (editable) -->
  <div v-else-if="view === 'rule'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? '规则设计' : 'Rule design' }}</strong><span class="cw-spacer"></span>
      <button v-if="path" type="button" class="cw-btn" @click="emit('source', path)">{{ zh ? '编辑源码' : 'Edit source' }}</button>
      <NButton v-if="ruleValid" size="small" type="primary" :loading="busy" @click="saveRule">{{ zh ? '保存' : 'Save' }}</NButton>
    </div>
    <div class="cw-scroll"><div class="cw-wrap">
      <SchemaForm v-if="ruleValid" :model-value="ruleState" :descriptor="ruleDescriptor" :zh="zh" @update:model-value="ruleState = $event" />
      <p v-else class="cw-empty">{{ zh ? '规则文件不是合法 JSON。' : 'Rule file is not valid JSON.' }}</p>
    </div></div>
  </div>

  <!-- Entity form (npc / location / encounter) -->
  <div v-else-if="view === 'entity'" class="cw-body">
    <div class="cw-head"><strong>{{ path }}</strong><span class="cw-spacer"></span>
      <button v-if="path" type="button" class="cw-btn" @click="emit('source', path)">{{ zh ? '编辑源码' : 'Edit source' }}</button>
      <NButton v-if="entityValid" size="small" type="primary" :loading="busy" @click="saveEntity">{{ zh ? '保存' : 'Save' }}</NButton>
    </div>
    <div class="cw-scroll"><div class="cw-wrap">
      <SchemaForm v-if="entityValid" :model-value="entityState" :descriptor="entityDescriptor" :zh="zh" @update:model-value="entityState = $event" />
      <p v-else class="cw-empty">{{ zh ? '实体文件不是合法 JSON。' : 'Entity file is not valid JSON.' }}</p>
    </div></div>
  </div>

  <!-- Scenes (adventure graph) -->
  <div v-else-if="view === 'scenes'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? '场景编辑' : 'Scenes' }}</strong><span class="cw-meta">{{ path }}</span><span class="cw-spacer"></span>
      <button v-if="path" type="button" class="cw-btn" @click="emit('source', path)">{{ zh ? '编辑源码' : 'Edit source' }}</button>
      <NButton v-if="scenesValid" size="small" type="primary" :loading="busy" @click="saveScenes">{{ zh ? '保存' : 'Save' }}</NButton>
    </div>
    <div class="cw-scroll"><div class="cw-wrap">
      <SchemaForm v-if="scenesValid" :model-value="scenesState" :descriptor="scenesDescriptor" :zh="zh" @update:model-value="scenesState = $event" />
      <p v-else class="cw-empty">{{ zh ? 'adventure.json 不是合法 JSON。' : 'adventure.json is not valid JSON.' }}</p>
      <div class="cw-hint">💡 {{ zh ? '名称/描述可直接改；转移、类型等高级字段保留，用「编辑源码」修改。' : 'Edit name/description here; transitions and types stay intact — use Edit source for those.' }}</div>
    </div></div>
  </div>

  <!-- Manifest (plugin.json) -->
  <div v-else-if="view === 'manifest'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? '工程信息' : 'Project info' }}</strong><span class="cw-spacer"></span>
      <button v-if="path" type="button" class="cw-btn" @click="emit('source', path)">{{ zh ? '编辑源码' : 'Edit source' }}</button>
      <NButton v-if="manifestValid" size="small" type="primary" :loading="busy" @click="saveManifest">{{ zh ? '保存' : 'Save' }}</NButton>
    </div>
    <div class="cw-scroll"><div class="cw-wrap">
      <SchemaForm v-if="manifestValid" :model-value="manifestState" :descriptor="manifestDescriptor" :zh="zh" @update:model-value="manifestState = $event" />
      <p v-else class="cw-empty">{{ zh ? 'plugin.json 不是合法 JSON。' : 'plugin.json is not valid JSON.' }}</p>
      <div class="cw-hint">💡 {{ zh ? '这里只改名称/版本/描述；id、类型、权限等由「编辑源码」处理。' : 'Only name/version/description here; id, type, permissions are under Edit source.' }}</div>
    </div></div>
  </div>

  <!-- World book (lorebook) -->
  <div v-else-if="view === 'lorebook'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? '世界书' : 'World book' }}</strong><span class="cw-meta">{{ path }}</span><span class="cw-spacer"></span>
      <button v-if="path" type="button" class="cw-btn" @click="emit('source', path)">{{ zh ? '编辑源码' : 'Edit source' }}</button>
      <NButton v-if="lorebookValid" size="small" type="primary" :loading="busy" @click="saveLorebook">{{ zh ? '保存' : 'Save' }}</NButton>
    </div>
    <div class="cw-scroll"><div class="cw-wrap">
      <SchemaForm v-if="lorebookValid" :model-value="lorebookState" :descriptor="lorebookDescriptor" :zh="zh" @update:model-value="lorebookState = $event" />
      <p v-else class="cw-empty">{{ zh ? '世界书文件不是合法 JSON。' : 'World book file is not valid JSON.' }}</p>
      <div class="cw-hint">💡 {{ zh ? '随包世界书（lorebook-v3）：书名 + 条目（名称/内容/关键词）。进游戏后可成为可编辑的书。' : 'Pack world book (lorebook-v3): name + entries. Becomes an editable book when brought into a game.' }}</div>
    </div></div>
  </div>

  <!-- Gameplay design doc -->
  <div v-else-if="view === 'gameplay'" class="cw-body">
    <div class="cw-head"><strong>{{ path }}</strong><span class="cw-spacer"></span><button v-if="path" type="button" class="cw-btn" @click="emit('source', path)">{{ zh ? '编辑源码' : 'Edit source' }}</button></div>
    <div class="cw-scroll"><div class="cw-wrap"><div class="cw-prose safe-markdown" v-html="renderMd(path ? (files[path] || '') : '')"></div></div></div>
  </div>

  <!-- Gameplay contract checklist -->
  <div v-else-if="view === 'contract'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? 'Provider 契约清单' : 'Provider checklist' }}</strong><span class="cw-meta">{{ contract.filter(item => item.done).length }} / {{ contract.length }}</span></div>
    <div class="cw-scroll"><div class="cw-wrap">
      <div v-for="item in contract" :key="item.label" class="cw-check" :class="{ done: item.done }"><i>{{ item.done ? '✓' : '' }}</i><span>{{ item.label }}</span></div>
      <div class="cw-hint">💡 {{ zh ? '玩法工程不会直接注册成可运行玩法；按清单逐项实现，注册等敏感操作仍需确认。' : 'Gameplay projects do not auto-register; implement each item, sensitive steps still need confirmation.' }}</div>
    </div></div>
  </div>

  <!-- Toolkit cards -->
  <div v-else-if="view === 'toolkit'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? '工具卡片' : 'Tool cards' }}</strong><span class="cw-meta">{{ tools.length }} {{ zh ? '个工具' : 'tools' }}</span></div>
    <div class="cw-scroll"><div class="cw-wrap">
      <div v-for="tool in tools" :key="tool" class="cw-card">
        <div class="cw-cardhead"><strong>{{ tool }}</strong><span class="cw-tag">{{ tool }}</span></div>
        <p class="cw-meta">{{ zh ? '运行时实现见 runtime/；输入输出 schema 由工具进程声明。' : 'Implementation in runtime/; schema declared by the tool process.' }}</p>
      </div>
      <div class="cw-card">
        <div class="cw-cardhead"><strong>{{ zh ? '试跑（本地演示）' : 'Try it (local demo)' }}</strong></div>
        <div class="cw-tooltest"><input v-model="toolInput" class="cw-toolinput" aria-label="骰式"><NButton size="small" type="primary" @click="runTool">{{ zh ? '试跑' : 'Run' }}</NButton></div>
        <div class="cw-toolout"><span v-for="(line, i) in toolOut" :key="i">{{ line }}</span></div>
      </div>
    </div></div>
  </div>

  <!-- Permissions -->
  <div v-else-if="view === 'perms'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? '权限与配置' : 'Permissions' }}</strong><span class="cw-meta">{{ permissions.length }}</span></div>
    <div class="cw-scroll"><div class="cw-wrap">
      <div v-for="perm in permissions" :key="perm" class="cw-perm"><code>{{ perm }}</code><span>{{ zh ? (permDesc[perm] || '') : '' }}</span></div>
      <div class="cw-hint">💡 {{ zh ? '权限在 plugin.json 声明，宿主启动时校验 entrypoint。' : 'Permissions are declared in plugin.json; the host validates the entrypoint on start.' }}</div>
    </div></div>
  </div>

  <!-- Mechanisms (rules / gameplay / tools) -->
  <div v-else-if="view === 'mechanisms'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? '机制' : 'Mechanics' }}</strong><span class="cw-meta">{{ zh ? '规则 / 玩法 / 工具' : 'Rules / Gameplay / Tools' }}</span></div>
    <div class="cw-scroll"><div class="cw-wrap">
      <div class="cw-card">
        <div class="cw-cardhead"><strong>{{ zh ? '规则' : 'Rules' }}</strong><span class="cw-tag">{{ zh ? '现成 dnd2024' : 'Built-in dnd2024' }}</span><span class="cw-spacer"></span>
          <button v-if="hasRuleFiles" type="button" class="cw-btn" @click="emit('select', firstRulePath())">{{ zh ? '打开规则' : 'Open rules' }}</button>
          <button type="button" class="cw-btn" @click="emit('create-sub', 'rule')">{{ zh ? '自定义规则' : 'Custom rules' }}</button>
        </div>
        <div class="cw-meta">{{ zh ? '默认引用现成运行时即可玩；要全新规则再新建「规则」工程。' : 'Uses the built-in runtime; create a Rule project for a new system.' }}</div>
      </div>
      <div class="cw-card">
        <div class="cw-cardhead"><strong>{{ zh ? '玩法' : 'Gameplay' }}</strong><span class="cw-tag plain">{{ zh ? '默认' : 'Default' }}</span><span class="cw-spacer"></span>
          <button type="button" class="cw-btn" @click="emit('create-sub', 'gameplay')">{{ zh ? '添加玩法' : 'Add gameplay' }}</button>
        </div>
        <div class="cw-meta">{{ zh ? '不改回合/推进就用默认；需要新玩法再添加（需实现 provider）。' : 'Keep default turns; add a gameplay for a new loop (needs a provider).' }}</div>
      </div>
      <div class="cw-card">
        <div class="cw-cardhead"><strong>{{ zh ? '工具' : 'Tools' }}</strong><span class="cw-tag plain">{{ zh ? '可选' : 'Optional' }}</span><span class="cw-spacer"></span>
          <button type="button" class="cw-btn" @click="emit('create-sub', 'toolkit')">{{ zh ? '添加工具' : 'Add tool' }}</button>
        </div>
        <div class="cw-meta">{{ zh ? '让 AI 在游戏里调用你的小工具（掷骰/查询…）再添加，作为独立插件。' : 'Let the AI call your helpers; added as a separate plugin.' }}</div>
      </div>
      <div class="cw-hint">💡 {{ zh ? '数据类（规则配置/世界/世界书）随冒险包一起；进程类（工具/自定义玩法）作为关联的独立包。' : 'Data kinds ship with the adventure; process kinds (tools/custom gameplay) are linked separate packages.' }}</div>
    </div></div>
  </div>

  <!-- Source file -->
  <div v-else class="cw-body">
    <div class="cw-head"><strong>{{ path || '—' }}</strong><span class="cw-spacer"></span>
      <button v-if="hasStructuredForm" type="button" class="cw-btn" @click="emit('form')">{{ zh ? '返回表格' : 'Back to form' }}</button>
      <button type="button" class="cw-btn" :class="{ primary: advanced }" @click="advanced ? advanced = false : startAdvanced()">{{ advanced ? (zh ? '只读' : 'Read-only') : (zh ? '高级编辑' : 'Advanced') }}</button>
      <NButton v-if="advanced" size="small" type="primary" :loading="busy" @click="saveSource">{{ zh ? '保存' : 'Save' }}</NButton>
      <button v-if="path" type="button" class="cw-link danger" @click="emit('remove', path)">{{ zh ? '删除' : 'Delete' }}</button>
    </div>
    <textarea v-if="advanced" v-model="draft" class="cw-codeedit" spellcheck="false" :aria-label="zh ? '源文件编辑器' : 'Source editor'"></textarea>
    <div v-else class="cw-scroll"><pre class="cw-code">{{ path ? (files[path] || '') : '' }}</pre></div>
  </div>
</template>

<style scoped>
.cw-body { display: flex; flex-direction: column; min-height: 0; height: 100%; }
.cw-head { flex: none; display: flex; align-items: center; gap: 8px; padding: 9px 14px; border-bottom: 1px solid var(--df-border-soft); }
.cw-head strong { font-size: 13px; font-weight: 600; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cw-spacer { flex: 1; }
.cw-meta { font-size: 11px; color: var(--df-text-muted); }
.cw-scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 16px clamp(14px, 5%, 40px); }
.cw-wrap { max-width: 680px; margin: 0 auto; display: grid; gap: 14px; }
.cw-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; }
.cw-stat { padding: 12px; border: 1px solid var(--df-border-soft); border-radius: 10px; background: var(--df-surface-1); }
.cw-stat span { display: block; font-size: 11px; color: var(--df-text-muted); }
.cw-stat b { font-size: 18px; font-weight: 600; }
.cw-hints { display: grid; gap: 8px; }
.cw-hint { padding: 9px 12px; border: 1px solid var(--df-border-soft); border-radius: 10px; background: var(--df-surface-1); font-size: 12px; color: var(--df-text-secondary); }
.cw-card { border: 1px solid var(--df-border-soft); border-radius: 10px; background: var(--df-surface-1); padding: 12px; display: grid; gap: 8px; }
.cw-cardhead { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cw-cardhead strong { font-size: 13px; font-weight: 600; }
.cw-tag { font-size: 11px; color: var(--df-interactive-strong); background: color-mix(in srgb, var(--df-interactive) 12%, transparent); border: 1px solid color-mix(in srgb, var(--df-interactive) 40%, var(--df-border-soft)); padding: 1px 7px; border-radius: 999px; }
.cw-tag.plain { color: var(--df-text-secondary); background: var(--df-surface-2); border-color: var(--df-border-soft); }
.cw-link { border: 0; background: none; color: var(--df-interactive-strong); font: inherit; font-size: 12px; cursor: pointer; padding: 2px 4px; }
.cw-link.danger { color: var(--df-danger-strong); }
.cw-chapter { display: grid; gap: 4px; }
.cw-chapter-title { font-size: 12px; font-weight: 600; color: var(--df-text-secondary); }
.cw-scenes { display: flex; flex-wrap: wrap; gap: 6px; }
.cw-scene { padding: 3px 9px; border: 1px solid var(--df-border-soft); border-radius: 8px; background: var(--df-surface-2); font-size: 12px; color: var(--df-text-secondary); }
.cw-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.cw-table th { text-align: left; font-weight: 600; color: var(--df-text-muted); font-size: 11px; padding: 6px 8px; border-bottom: 1px solid var(--df-border-soft); }
.cw-table td { padding: 7px 8px; border-bottom: 1px solid var(--df-border-soft); }
.cw-kv { display: grid; grid-template-columns: 130px minmax(0, 1fr); gap: 6px 12px; font-size: 12px; margin: 0; }
.cw-kv dt { color: var(--df-text-muted); }
.cw-kv dd { margin: 0; }
.cw-check { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border: 1px solid var(--df-border-soft); border-radius: 10px; background: var(--df-surface-1); font-size: 12px; }
.cw-check i { width: 18px; height: 18px; display: grid; place-items: center; border-radius: 50%; background: var(--df-surface-2); border: 1px solid var(--df-border-soft); font-style: normal; font-size: 11px; flex: none; }
.cw-check.done i { background: var(--df-success-strong, #2e7d32); color: var(--df-surface-1); border-color: transparent; }
.cw-tooltest { display: flex; gap: 8px; align-items: center; }
.cw-toolinput { height: 30px; padding: 0 10px; border: 1px solid var(--df-border-soft); border-radius: 8px; background: var(--df-surface-2); color: var(--df-text); font-family: ui-monospace, Consolas, monospace; font-size: 12px; width: 130px; }
.cw-toolout { display: grid; gap: 3px; font-family: ui-monospace, Consolas, monospace; font-size: 12px; color: var(--df-success-strong, #2e7d32); }
.cw-perm { display: flex; align-items: baseline; gap: 10px; padding: 8px 12px; border: 1px solid var(--df-border-soft); border-radius: 10px; background: var(--df-surface-1); }
.cw-perm code { font-size: 12px; color: var(--df-interactive-strong); flex: none; }
.cw-perm span { font-size: 11px; color: var(--df-text-muted); }
.cw-btn { padding: 4px 10px; border: 1px solid var(--df-border-soft); border-radius: 8px; background: transparent; color: var(--df-text-secondary); font: inherit; font-size: 12px; cursor: pointer; }
.cw-btn.primary { border-color: var(--df-interactive); color: var(--df-interactive-strong); }
.cw-code { margin: 0; font-family: ui-monospace, Consolas, monospace; font-size: 12px; line-height: 1.7; white-space: pre-wrap; word-break: break-word; }
.cw-codeedit { flex: 1; min-height: 0; width: 100%; box-sizing: border-box; border: 0; background: var(--df-surface-1); color: var(--df-text); font-family: ui-monospace, Consolas, monospace; font-size: 12px; line-height: 1.7; padding: 14px; resize: none; }
.cw-prose { font-size: 13px; line-height: 1.85; }
.cw-empty { color: var(--df-text-muted); font-size: 12px; }
</style>
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { NButton } from 'naive-ui'
import { computeContentOverview } from '../contentOverview'
import { manuscriptPaths, parseSections } from '../manuscript/structure'
import { renderSafeMarkdown } from '@/utils/markdown'
import type { CreatorAdventureStructure } from '@/api/creator'
import type { NavView } from './nav'

const props = defineProps<{
  files: Record<string, string>
  kind: string
  zh: boolean
  view: NavView
  path?: string
  revision: number
  busy?: boolean
  structure?: CreatorAdventureStructure[]
}>()
const emit = defineEmits<{
  save: [path: string, content: string]
  remove: [path: string]
  select: [path: string]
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

// ── Rule form ───────────────────────────────────────────────
const rule = computed(() => {
  if (!props.path) return null
  try { return JSON.parse(props.files[props.path] || '{}') } catch { return null }
})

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

  <!-- Rule form -->
  <div v-else-if="view === 'rule'" class="cw-body">
    <div class="cw-head"><strong>{{ zh ? '规则设计' : 'Rule design' }}</strong><span class="cw-spacer"></span><button v-if="path" type="button" class="cw-btn" @click="emit('select', path)">{{ zh ? '编辑源码' : 'Edit source' }}</button></div>
    <div class="cw-scroll"><div class="cw-wrap">
      <template v-if="rule">
        <div class="cw-card">
          <div class="cw-cardhead"><strong>{{ zh ? '属性' : 'Attributes' }}</strong><span class="cw-tag plain">{{ (rule.attributes || []).length }}</span></div>
          <table class="cw-table"><thead><tr><th>{{ zh ? '键' : 'Key' }}</th><th>{{ zh ? '名称' : 'Name' }}</th><th>{{ zh ? '最小' : 'Min' }}</th><th>{{ zh ? '最大' : 'Max' }}</th></tr></thead>
            <tbody><tr v-for="attr in rule.attributes || []" :key="attr.key"><td><code>{{ attr.key }}</code></td><td>{{ attr.name }}</td><td>{{ attr.min }}</td><td>{{ attr.max }}</td></tr></tbody></table>
        </div>
        <div class="cw-card">
          <div class="cw-cardhead"><strong>{{ zh ? '检定机制' : 'Check mechanic' }}</strong><span class="cw-tag">{{ rule.dice_system || 'd20' }}</span></div>
          <dl class="cw-kv">
            <dt>{{ zh ? '比较方式' : 'Comparison' }}</dt><dd>{{ rule.check_mechanic?.comparison || '—' }}</dd>
            <dt>{{ zh ? '大成功 / 大失败' : 'Critical' }}</dt><dd>{{ rule.check_mechanic?.critical?.success ?? '—' }} / {{ rule.check_mechanic?.critical?.failure ?? '—' }}</dd>
            <dt>{{ zh ? '生命公式' : 'HP formula' }}</dt><dd><code>{{ rule.hp_formula || '—' }}</code></dd>
            <dt>{{ zh ? '点数池' : 'Point pool' }}</dt><dd>{{ rule.attribute_points ?? '—' }}</dd>
          </dl>
        </div>
        <div class="cw-card">
          <div class="cw-cardhead"><strong>{{ zh ? '技能' : 'Skills' }}</strong><span class="cw-tag plain">{{ (rule.skills || []).length }}</span></div>
          <p v-if="!(rule.skills || []).length" class="cw-meta">{{ zh ? '还没有技能定义。' : 'No skills defined yet.' }}</p>
          <div v-else class="cw-scenes"><span v-for="skill in rule.skills" :key="skill.key || skill.name" class="cw-scene">{{ skill.name || skill.key }}</span></div>
        </div>
      </template>
      <p v-else class="cw-empty">{{ zh ? '规则文件不是合法 JSON。' : 'Rule file is not valid JSON.' }}</p>
    </div></div>
  </div>

  <!-- Gameplay design doc -->
  <div v-else-if="view === 'gameplay'" class="cw-body">
    <div class="cw-head"><strong>{{ path }}</strong><span class="cw-spacer"></span><button v-if="path" type="button" class="cw-btn" @click="emit('select', path)">{{ zh ? '编辑源码' : 'Edit source' }}</button></div>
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

  <!-- Source file -->
  <div v-else class="cw-body">
    <div class="cw-head"><strong>{{ path || '—' }}</strong><span class="cw-spacer"></span>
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
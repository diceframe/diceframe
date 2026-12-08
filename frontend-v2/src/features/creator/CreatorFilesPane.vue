<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { NButton, NInput } from 'naive-ui'
import { creatorApi, type CreatorProject } from '@/api/creator'
import { useLocale } from '@/composables/useLocale'
import { useConfirm } from '@/composables/useConfirm'

const props = defineProps<{
  projectId: string
  revisionHint?: number
  staleVersion?: number
}>()

const emit = defineEmits<{
  'update:revision': [revision: number]
}>()

const { t, locale } = useLocale()
const { confirm } = useConfirm()
const projectData = ref<CreatorProject | null>(null)
const selectedFile = ref('')
const selectedContent = ref('')
const loadedBaseline = ref('')
const advancedEdit = ref(false)
const fileSearch = ref('')
const editorGroup = ref<'overview' | 'content' | 'rules' | 'docs' | 'all'>('overview')
const externalUpdatePending = ref(false)

const EDITOR_GROUPS = [
  { id: 'overview' as const, test: (p: string) => ['plugin.json', 'config.schema.json', 'README.md', 'manifest.json'].includes(p) },
  { id: 'content' as const, test: (p: string) => p.startsWith('content/') || p.startsWith('adventures/') || p.startsWith('manuscript/') },
  { id: 'rules' as const, test: (p: string) => p.startsWith('rules/') || p.startsWith('content/rules/') },
  { id: 'docs' as const, test: (p: string) => p.startsWith('docs/') },
]
const EDITOR_GROUP_KEYS = {
  overview: 'creatorEditorGroupOverview',
  content: 'creatorEditorGroupContent',
  rules: 'creatorEditorGroupRules',
  docs: 'creatorEditorGroupDocs',
  all: 'creatorEditorGroupAll',
} as const

const projectFiles = computed(() => Object.keys(projectData.value?.files || {}).sort())
const groupFiles = computed(() => {
  if (editorGroup.value === 'all') return projectFiles.value
  const group = EDITOR_GROUPS.find(g => g.id === editorGroup.value)
  return projectFiles.value.filter(p => group?.test(p))
})
const filteredFiles = computed(() => {
  const needle = fileSearch.value.trim().toLowerCase()
  return needle ? groupFiles.value.filter(p => p.toLowerCase().includes(needle)) : groupFiles.value
})

const isDirty = computed(() => advancedEdit.value && selectedFile.value !== '' && selectedContent.value !== loadedBaseline.value)

watch(editorGroup, () => { fileSearch.value = '' })

async function loadProjectFiles(force = false) {
  const targetId = props.projectId
  if (!targetId) return
  if (!force && projectData.value?.id === targetId) return
  try {
    const r = await creatorApi.read(targetId)
    if (props.projectId !== targetId) return
    projectData.value = r.project
    emit('update:revision', r.project.revision)
    if (selectedFile.value) {
      const nextText = r.project.files[selectedFile.value] ?? ''
      if (isDirty.value) {
        if (nextText !== loadedBaseline.value) externalUpdatePending.value = true
      } else {
        selectedContent.value = nextText
        loadedBaseline.value = nextText
        externalUpdatePending.value = false
      }
    }
  } catch { /* silent */ }
}

function selectFile(path: string) {
  if (!projectData.value) return
  selectedFile.value = path
  const content = projectData.value.files[path] || ''
  selectedContent.value = content
  loadedBaseline.value = content
  externalUpdatePending.value = false
}

function applyLatestSelected() {
  if (!projectData.value || !selectedFile.value) return
  const nextText = projectData.value.files[selectedFile.value] ?? ''
  selectedContent.value = nextText
  loadedBaseline.value = nextText
  externalUpdatePending.value = false
}

async function saveFile() {
  if (!projectData.value || !selectedFile.value) return
  try {
    const r = await creatorApi.update(projectData.value.id, {
      expected_revision: projectData.value.revision,
      files: { [selectedFile.value]: selectedContent.value },
    })
    projectData.value = r.project
    loadedBaseline.value = selectedContent.value
    externalUpdatePending.value = false
    emit('update:revision', r.project.revision)
  } catch { /* silent */ }
}

async function deleteFile(path: string) {
  if (!projectData.value) return
  if (!(await confirm({ content: locale.value === 'zh-CN' ? `删除 ${path}？` : `Delete ${path}?` }))) return
  try {
    const r = await creatorApi.update(projectData.value.id, {
      expected_revision: projectData.value.revision,
      remove: [path],
    })
    projectData.value = r.project
    emit('update:revision', r.project.revision)
    if (selectedFile.value === path) {
      selectedFile.value = ''
      selectedContent.value = ''
      loadedBaseline.value = ''
      externalUpdatePending.value = false
    }
  } catch { /* silent */ }
}

watch(() => props.projectId, () => {
  projectData.value = null
  selectedFile.value = ''
  selectedContent.value = ''
  loadedBaseline.value = ''
  externalUpdatePending.value = false
  void loadProjectFiles(true)
}, { immediate: true })

watch([() => props.revisionHint, () => props.staleVersion], () => {
  void loadProjectFiles(true)
})
</script>

<template>
  <div class="assistant-workspace-body creator-files-body">
    <div class="creator-files-toolbar">
      <div class="creator-file-tabs">
        <button
          v-for="g in ['overview', 'content', 'rules', 'docs', 'all'] as const"
          :key="g"
          type="button"
          :class="{ active: editorGroup === g }"
          @click="editorGroup = g"
        >
          {{ t(EDITOR_GROUP_KEYS[g]) }}
        </button>
      </div>
      <div class="creator-files-actions">
        <button type="button" class="creator-adv-toggle" @click="advancedEdit = !advancedEdit">
          {{ advancedEdit ? (locale === 'zh-CN' ? '只读' : 'Read-only') : (locale === 'zh-CN' ? '高级编辑' : 'Advanced') }}
        </button>
      </div>
    </div>
    <NInput v-model:value="fileSearch" size="small" clearable :placeholder="t('creatorFileSearchPlaceholder')" />
    <div class="creator-file-list">
      <div
        v-for="path in filteredFiles"
        :key="path"
        class="creator-file-row"
        :class="{ active: path === selectedFile }"
        @click="selectFile(path)"
      >
        <span class="creator-file-name">{{ path }}</span>
        <button type="button" class="creator-file-del" @click.stop="deleteFile(path)">×</button>
      </div>
      <p v-if="!filteredFiles.length" class="muted" style="font-size:12px;padding:4px">
        {{ fileSearch ? t('creatorFileSearchEmpty') : t('creatorEditorGroupEmpty') }}
      </p>
    </div>
    <div v-if="selectedFile" class="creator-file-content">
      <div v-if="externalUpdatePending" class="creator-file-stale" data-testid="creator-file-external-update">
        <span>{{ locale === 'zh-CN' ? `文件已在外部更新（r${projectData?.revision ?? ''}），是否更新预览？` : `File updated externally (r${projectData?.revision ?? ''}). Refresh preview?` }}</span>
        <button type="button" class="creator-adv-toggle" @click="applyLatestSelected">{{ locale === 'zh-CN' ? '更新预览' : 'Refresh' }}</button>
        <button type="button" class="creator-adv-toggle" @click="externalUpdatePending = false">{{ locale === 'zh-CN' ? '保留草稿' : 'Keep draft' }}</button>
      </div>
      <code style="font-size:11px;color:var(--df-text-muted)">{{ selectedFile }}</code>
      <textarea v-model="selectedContent" class="creator-file-textarea" spellcheck="false" :readonly="!advancedEdit" />
      <NButton v-if="advancedEdit" size="small" @click="saveFile">{{ locale === 'zh-CN' ? '保存' : 'Save' }}</NButton>
    </div>
  </div>
</template>

<style scoped>
.creator-files-body { gap: 8px; padding: 10px 12px; }
.creator-files-toolbar { display: flex; align-items: center; justify-content: space-between; gap: .5rem; flex-wrap: wrap; }
.creator-adv-toggle { padding: .15rem .5rem; border: 1px solid var(--df-border-soft); border-radius: 999px; background: transparent; color: var(--df-interactive-strong); font-size: .72rem; font-weight: 700; cursor: pointer; }
.creator-file-tabs { display: flex; flex-wrap: wrap; gap: .25rem; }
.creator-file-tabs button { padding: .2rem .55rem; border: 1px solid var(--df-border-soft); border-radius: 999px; background: transparent; color: var(--df-text-muted); font-size: .72rem; font-weight: 600; cursor: pointer; }
.creator-file-tabs button.active { color: var(--df-text); border-color: var(--df-interactive); background: color-mix(in srgb, var(--df-interactive) 12%, var(--df-surface-2)); }
.creator-file-list { display: grid; gap: .15rem; max-height: 120px; overflow-y: auto; }
.creator-file-row { display: flex; align-items: center; border-radius: var(--df-radius-sm); cursor: pointer; }
.creator-file-row:hover, .creator-file-row.active { background: var(--df-surface-2); }
.creator-file-name { flex: 1; overflow: hidden; padding: .28rem .4rem; font-size: .76rem; color: var(--df-text-muted); text-overflow: ellipsis; white-space: nowrap; }
.creator-file-row.active .creator-file-name, .creator-file-row:hover .creator-file-name { color: var(--df-text); }
.creator-file-del { display: none; align-items: center; justify-content: center; width: 18px; height: 18px; border: 0; background: transparent; color: var(--df-text-muted); font-size: .82rem; cursor: pointer; border-radius: var(--df-radius-sm); margin-right: .2rem; flex: 0 0 auto; }
.creator-file-row:hover .creator-file-del { display: inline-flex; }
.creator-file-del:hover { color: var(--df-danger-strong); }
.creator-file-content { display: flex; flex-direction: column; gap: .3rem; }
.creator-file-stale { display: flex; flex-wrap: wrap; align-items: center; gap: .35rem; padding: .35rem .5rem; border: 1px solid color-mix(in srgb, var(--df-interactive) 45%, var(--df-border-soft)); border-radius: var(--df-radius-sm); background: color-mix(in srgb, var(--df-interactive) 10%, var(--df-surface-2)); font-size: .74rem; }
.creator-file-textarea { min-height: 100px; width: 100%; box-sizing: border-box; resize: vertical; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-sm); padding: .45rem; color: var(--df-text); background: var(--df-surface-2); font: .76rem/1.5 ui-monospace, Consolas, monospace; }
.creator-file-textarea[readonly] { opacity: .7; }
</style>

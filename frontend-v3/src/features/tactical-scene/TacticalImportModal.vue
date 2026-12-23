<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { AlertTriangle, CheckCircle2, FileJson, ShieldAlert, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { ApiError, errorMessage } from '@/api/client'
import { catalogApi } from '@/api/modules/catalog'
import { useAppLocale } from '@/lib/i18n'
import { inspectTacticalImportFile } from './tacticalDocument'

type ImportMode = 'portable' | 'foundry'
type FoundryAction = 'create' | 'update' | 'duplicate' | 'skip'

interface FoundryIssue { level: string; path: string; detail: string }
interface FoundryMissingRef { kind: string; path: string; external_id: string }
interface FoundryReport {
  source_version?: string
  level: string
  issues: FoundryIssue[]
  preserved_fields: string[]
  unknown_fields: string[]
  missing_references: FoundryMissingRef[]
  warnings: string[]
  contains_script: boolean
}
interface FoundryPlanItem {
  canonical_id: string
  display_name: string
  conflict: 'existing' | 'new'
  existing_revision: number | null
  level: string
  contains_script: boolean
  report: FoundryReport
}
interface FoundryPlan {
  items: FoundryPlanItem[]
  scrubbed_fields: string[]
}

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  initialMode?: ImportMode
}>(), { initialMode: 'portable' })

const emit = defineEmits<{
  close: []
  imported: []
}>()

const { t } = useAppLocale()

const mode = ref<ImportMode>(props.initialMode)
const sourceVersion = ref<'v14' | 'v13'>('v14')
const fileName = ref('')
const detectedFormat = ref<'portable' | 'foundry' | 'uvtt' | ''>('')
const parsedPayload = ref<Record<string, unknown> | null>(null)
const jsonText = ref('')
const busy = ref<'idle' | 'preview' | 'commit'>('idle')
const error = ref('')
const stale = ref(false)

// Portable preview/result state
const portablePreview = ref<{
  action: 'create' | 'noop'
  scene_id: string
  revision: number
  name_collision: boolean
} | null>(null)
const confirmNameCollision = ref(false)
const nameConflict = ref(false)
const portableResult = ref<{ created: boolean; scene_id: string; revision: number } | null>(null)

// Foundry preview/result state
const foundryPreview = ref<{
  plan_digest: string
  plan: FoundryPlan
  contains_script: boolean
  level: string
} | null>(null)
const foundryActions = reactive<Record<string, FoundryAction>>({})
const operationId = ref('')
const foundryResult = ref<{
  idempotent: boolean
  operation_id: string
  receipt: { revision: number; items: Array<{ canonical_id: string; action: FoundryAction; status: string }> }
} | null>(null)

const LEVEL_KEYS: Record<string, string> = {
  convertible: 'tacticalLevelConvertible',
  saved_not_runnable: 'tacticalLevelSavedNotRunnable',
  degraded_display: 'tacticalLevelDegradedDisplay',
  missing_external_ref: 'tacticalLevelMissingRef',
  missing_module_dependency: 'tacticalLevelMissingModule',
  unsupported_ruleset: 'tacticalLevelUnsupportedRuleset',
  unknown_future_structure: 'tacticalLevelUnknownStructure',
  contains_script: 'tacticalLevelContainsScript',
}

function levelLabel(level: string): string {
  return LEVEL_KEYS[level] ? t(LEVEL_KEYS[level]) : level
}

function actionLabel(action: FoundryAction): string {
  if (action === 'create') return t('tacticalPolicyCreate')
  if (action === 'update') return t('tacticalPolicyUpdate')
  if (action === 'duplicate') return t('tacticalPolicyDuplicate')
  return t('tacticalPolicySkip')
}

function foundryOptionsFor(item: FoundryPlanItem): FoundryAction[] {
  return item.conflict === 'existing' ? ['update', 'duplicate', 'skip'] : ['create', 'duplicate', 'skip']
}

function setSourceVersion(value: string | number) {
  if (value === 'v14' || value === 'v13') sourceVersion.value = value
}

function setFoundryAction(canonicalId: string, value: string | number) {
  if (value === 'create' || value === 'update' || value === 'duplicate' || value === 'skip') {
    foundryActions[canonicalId] = value
  }
}

const canCommitPortable = computed(() =>
  Boolean(portablePreview.value)
  && !portableResult.value
  && busy.value === 'idle'
  && (!portablePreview.value?.name_collision || confirmNameCollision.value),
)

function resetState(nextMode = mode.value) {
  mode.value = nextMode
  fileName.value = ''
  detectedFormat.value = ''
  parsedPayload.value = null
  jsonText.value = ''
  error.value = ''
  stale.value = false
  portablePreview.value = null
  confirmNameCollision.value = false
  nameConflict.value = false
  portableResult.value = null
  foundryPreview.value = null
  foundryResult.value = null
  for (const k of Object.keys(foundryActions)) delete foundryActions[k]
}

async function onFilePick(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  error.value = ''
  stale.value = false
  portablePreview.value = null
  portableResult.value = null
  foundryPreview.value = null
  foundryResult.value = null
  fileName.value = file.name
  const inspected = await inspectTacticalImportFile(file)
  input.value = ''
  if (!inspected.ok) {
    parsedPayload.value = null
    jsonText.value = ''
    error.value = t(inspected.errorKey)
    return
  }
  detectedFormat.value = inspected.format
  parsedPayload.value = inspected.payload
  jsonText.value = JSON.stringify(inspected.payload, null, 2)
  mode.value = inspected.format === 'foundry' ? 'foundry' : 'portable'
}

function resolvePayload(): Record<string, unknown> | null {
  if (parsedPayload.value && !jsonText.value.trim()) return parsedPayload.value
  if (jsonText.value.trim()) {
    try {
      const parsed = JSON.parse(jsonText.value)
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return parsed as Record<string, unknown>
      }
    } catch {
      error.value = t('tacticalImportInvalidJson')
      return null
    }
  }
  return parsedPayload.value
}

async function runPreview() {
  if (!props.gameKey || busy.value !== 'idle') return
  const payload = resolvePayload()
  if (!payload) return
  parsedPayload.value = payload
  busy.value = 'preview'
  error.value = ''
  stale.value = false
  nameConflict.value = false
  try {
    if (mode.value === 'foundry') {
      const res = await catalogApi.foundryScenePreview(props.gameKey, payload, sourceVersion.value) as unknown as {
        plan_digest: string
        plan: FoundryPlan
        contains_script: boolean
        level: string
      }
      foundryPreview.value = res
      foundryResult.value = null
      for (const k of Object.keys(foundryActions)) delete foundryActions[k]
      for (const item of res.plan?.items || []) {
        foundryActions[item.canonical_id] = item.conflict === 'existing' ? 'update' : 'create'
      }
      operationId.value = `import-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
    } else {
      const res = await catalogApi.previewImportTacticalScene(props.gameKey, payload) as unknown as {
        action: 'create' | 'noop'
        scene_id: string
        revision: number
        name_collision: boolean
      }
      portablePreview.value = res
      portableResult.value = null
      confirmNameCollision.value = false
    }
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = 'idle'
  }
}

async function runCommit() {
  if (!props.gameKey || busy.value !== 'idle') return
  busy.value = 'commit'
  error.value = ''
  try {
    if (mode.value === 'foundry' && foundryPreview.value) {
      const policies: Record<string, { action: FoundryAction; expected_revision?: number }> = {}
      for (const item of foundryPreview.value.plan.items || []) {
        const action = foundryActions[item.canonical_id] || (item.conflict === 'existing' ? 'update' : 'create')
        policies[item.canonical_id] = action === 'update'
          ? { action, expected_revision: item.existing_revision ?? 0 }
          : { action }
      }
      const res = await catalogApi.foundrySceneCommit(props.gameKey, {
        plan: foundryPreview.value.plan,
        plan_digest: foundryPreview.value.plan_digest,
        policies,
        operation_id: operationId.value,
      }) as unknown as {
        idempotent: boolean
        operation_id: string
        receipt: { revision: number; items: Array<{ canonical_id: string; action: FoundryAction; status: string }> }
      }
      foundryResult.value = res
      emit('imported')
    } else if (parsedPayload.value && portablePreview.value) {
      const res = await catalogApi.importTacticalScene(props.gameKey, parsedPayload.value, {
        confirm_name_collision: confirmNameCollision.value,
        expected_revision: portablePreview.value.revision,
      }) as unknown as { created?: boolean; scene_id?: string; revision?: number }
      portableResult.value = {
        created: res.created !== false,
        scene_id: String(res.scene_id || portablePreview.value.scene_id),
        revision: Number(res.revision ?? portablePreview.value.revision),
      }
      emit('imported')
    }
  } catch (cause) {
    if (cause instanceof ApiError && (cause.code === 'foundry_import_stale' || cause.code === 'tactical_scene_stale_revision')) {
      stale.value = true
    } else if (cause instanceof ApiError && cause.code === 'scene_import_name_conflict') {
      nameConflict.value = true
      error.value = errorMessage(cause)
    } else {
      error.value = errorMessage(cause)
    }
  } finally {
    busy.value = 'idle'
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) resetState(props.initialMode)
  },
)
</script>

<template>
  <DfModal :open="open" :title="t('importScene')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-4 text-xs">
      <!-- Mode Selector -->
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5">
          <button
            type="button"
            class="h-7 px-3 rounded-lg cursor-pointer"
            :class="mode === 'portable' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
            @click="mode = 'portable'; foundryPreview = null; portablePreview = null"
          >
            <FileJson class="h-3.5 w-3.5 inline mr-1" />{{ t('tacticalImportPortableTab') }}
          </button>
          <button
            type="button"
            class="h-7 px-3 rounded-lg cursor-pointer"
            :class="mode === 'foundry' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
            @click="mode = 'foundry'; foundryPreview = null; portablePreview = null"
          >
            <Upload class="h-3.5 w-3.5 inline mr-1" />{{ t('tacticalImportFvtt') }}
          </button>
        </div>

        <DfSelect
          v-if="mode === 'foundry'"
          size="xs"
          :model-value="sourceVersion"
          :disabled="busy !== 'idle' || Boolean(foundryPreview)"
          :aria-label="t('tacticalImportFvtt')"
          @update:model-value="setSourceVersion"
        >
          <option value="v14">FVTT v14</option>
          <option value="v13">FVTT v13</option>
        </DfSelect>
      </div>

      <!-- File Picker (accepts .json / .dd2vtt / .uvtt; explicitly rejects .zip safely) -->
      <div v-if="!portableResult && !foundryResult" class="space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-dashed border-[var(--border-default)] bg-[var(--bg-surface-2)]/50 p-3">
          <div class="space-y-0.5">
            <p class="font-medium text-[var(--text-primary)]">{{ fileName || t('tacticalImportChooseFileHint') }}</p>
            <p class="text-[11px] text-[var(--text-muted)]">{{ t('tacticalImportFormatsHint') }}</p>
          </div>
          <label class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer">
            <Upload class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('tacticalImportPickFile') }}</span>
            <input type="file" accept=".json,.dd2vtt,.uvtt,application/json" class="hidden" :disabled="busy !== 'idle'" @change="onFilePick" />
          </label>
        </div>

        <p v-if="detectedFormat === 'uvtt'" class="rounded-lg bg-[var(--accent-soft)]/50 px-3 py-1.5 text-[var(--accent-strong)]">
          {{ t('tacticalImportUvttConverted') }}
        </p>

        <DfTextarea
          v-model="jsonText"
          rows="4"
          :placeholder="t('tacticalImportPasteJsonPlaceholder')"
          :aria-label="t('tacticalImportPasteJsonPlaceholder')"
          class="p-2.5 font-mono text-[11px]"
        />
      </div>

      <p v-if="error" class="flex items-start gap-2 rounded-xl border border-[var(--danger)]/35 bg-[var(--danger-soft)] p-3 text-[var(--danger)]">
        <AlertTriangle class="h-4 w-4 shrink-0 mt-0.5" />
        <span>{{ error }}</span>
      </p>

      <div v-if="stale" class="flex items-center justify-between gap-2 rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-3 text-[var(--warning)]">
        <span>{{ t('tacticalImportStaleHint') }}</span>
        <DfButton size="xs" variant="outline" :disabled="busy !== 'idle'" @click="runPreview">{{ t('tacticalPreviewImport') }}</DfButton>
      </div>

      <!-- Portable Scene Preview -->
      <section v-if="portablePreview && !portableResult" class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-2">
        <div class="flex items-center justify-between">
          <strong class="text-[var(--accent-strong)]">{{ t('tacticalImportPreviewTitle') }}</strong>
          <span class="font-mono text-[11px] text-[var(--text-muted)]">{{ portablePreview.scene_id }} (r{{ portablePreview.revision }})</span>
        </div>
        <p class="text-[var(--text-secondary)]">
          {{ portablePreview.action === 'create' ? t('tacticalPortableWillCreate') : t('tacticalPortableNoop') }}
        </p>
        <label v-if="portablePreview.name_collision || nameConflict" class="flex items-center gap-2 rounded-lg bg-[var(--warning-soft)] p-2.5 text-[var(--warning)] cursor-pointer">
          <DfSwitch v-model="confirmNameCollision" :label="t('tacticalImportConfirmNameCollision')" />
          <span>{{ t('tacticalImportConfirmNameCollision') }}</span>
        </label>
      </section>

      <!-- Foundry Conversion Report & Conflict Plan -->
      <section v-if="foundryPreview && !foundryResult" class="space-y-3 max-h-[42vh] overflow-y-auto pr-1">
        <div
          v-for="item in foundryPreview.plan.items"
          :key="item.canonical_id"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3.5 space-y-2.5"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <strong class="text-[13px] text-[var(--text-primary)]">{{ item.display_name || item.canonical_id }}</strong>
              <span class="ml-2 px-2 py-0.5 rounded-full text-[10.5px] font-semibold bg-[var(--bg-surface-1)] border border-[var(--border-subtle)]">
                {{ levelLabel(item.report?.level || item.level) }}
              </span>
            </div>
            <div class="shrink-0">
              <DfSelect
                size="xs"
                class="h-7 w-28 rounded-lg bg-[var(--bg-surface-1)] text-xs"
                :model-value="foundryActions[item.canonical_id]"
                :aria-label="item.display_name || item.canonical_id"
                @update:model-value="setFoundryAction(item.canonical_id, $event)"
              >
                <option v-for="act in foundryOptionsFor(item)" :key="act" :value="act">{{ actionLabel(act) }}</option>
              </DfSelect>
            </div>
          </div>

          <p v-if="item.report?.contains_script || item.contains_script" class="flex items-center gap-1.5 rounded-lg bg-[var(--danger-soft)] px-2.5 py-1.5 text-[var(--danger)]">
            <ShieldAlert class="h-3.5 w-3.5 shrink-0" />
            <span>{{ t('tacticalImportScriptWarning') }}</span>
          </p>

          <div v-if="item.report?.issues?.length" class="space-y-1">
            <p class="font-semibold text-[var(--text-secondary)]">{{ t('tacticalReportIssues') }} ({{ item.report.issues.length }})</p>
            <ul class="list-disc pl-4 space-y-0.5 text-[11px] text-[var(--text-secondary)]">
              <li v-for="(iss, idx) in item.report.issues" :key="idx">
                <code class="font-mono text-[10.5px]">{{ iss.path }}</code> — {{ iss.detail }}
              </li>
            </ul>
          </div>
          <p v-else class="text-[11px] text-[var(--text-muted)]">{{ t('tacticalReportNoIssues') }}</p>

          <ul v-if="item.report?.warnings?.length" class="list-disc pl-4 text-[11px] text-[var(--warning)]">
            <li v-for="(w, idx) in item.report.warnings" :key="idx">{{ w }}</li>
          </ul>

          <div v-if="item.report?.missing_references?.length" class="text-[11px] text-[var(--text-muted)]">
            <span class="font-semibold">{{ t('tacticalReportMissingRefs') }}:</span>
            {{ item.report.missing_references.map(r => `${r.kind}:${r.path}`).join(', ') }}
          </div>

          <div class="flex flex-wrap gap-3 text-[11px] text-[var(--text-muted)] pt-1 border-t border-[var(--border-subtle)]">
            <span>{{ t('tacticalReportPreserved') }}: {{ item.report?.preserved_fields?.length || 0 }}</span>
            <span>{{ t('tacticalReportUnknown') }}: {{ item.report?.unknown_fields?.length || 0 }}</span>
            <span v-if="foundryPreview.plan.scrubbed_fields?.length">
              {{ t('tacticalReportScrubbed') }}: {{ foundryPreview.plan.scrubbed_fields.length }}
            </span>
          </div>
        </div>
      </section>

      <!-- Import Receipt -->
      <section v-if="portableResult || foundryResult" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 p-4 space-y-2">
        <div class="flex items-center gap-2 text-sm font-semibold text-[var(--accent-strong)]">
          <CheckCircle2 class="h-4 w-4" />
          <span>{{ t('importSuccess') }}</span>
        </div>
        <p v-if="portableResult" class="text-[var(--text-secondary)]">
          {{ portableResult.scene_id }} (r{{ portableResult.revision }})
        </p>
        <ul v-if="foundryResult" class="list-disc pl-4 space-y-0.5 text-[var(--text-secondary)]">
          <li v-for="row in foundryResult.receipt.items" :key="row.canonical_id">
            <code>{{ row.canonical_id }}</code> · {{ actionLabel(row.action) }} ({{ row.status }})
          </li>
        </ul>
      </section>
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('close') }}</DfButton>
      <template v-if="!portableResult && !foundryResult">
        <DfButton variant="outline" :loading="busy === 'preview'" :disabled="!jsonText.trim() && !parsedPayload" @click="runPreview">
          {{ t('tacticalPreviewImport') }}
        </DfButton>
        <DfButton
          v-if="mode === 'foundry' ? Boolean(foundryPreview) : Boolean(portablePreview)"
          variant="primary"
          :loading="busy === 'commit'"
          :disabled="mode === 'portable' && !canCommitPortable"
          @click="runCommit"
        >
          {{ t('tacticalCommitImport') }}
        </DfButton>
      </template>
      <DfButton v-else variant="outline" @click="resetState(mode)">{{ t('tacticalImportStartOver') }}</DfButton>
    </template>
  </DfModal>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { FilePlus2, Save, SortAsc } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect, { type DfSelectOption } from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { useAppLocale } from '@/lib/i18n'
import type { WorkbenchPatchOp, WorkbenchSourceAuthoringDescriptor } from './api'
import {
  evidenceOutOfOrder,
  sourceBlockRows,
  sourceSectionRows,
  type SourceBlockRow,
} from './sourceAuthoringModel'
import { useSourceAuthoring } from './sourceAuthoringContext'

const props = defineProps<{
  plan: Record<string, unknown>
  descriptor: WorkbenchSourceAuthoringDescriptor | null
  disabled: boolean
}>()

const { t } = useAppLocale()
const authoring = useSourceAuthoring()
const selectedBlockId = ref('')
const editedText = ref('')
const editedSeeAlso = ref('')
const newBlockId = ref('')
const newBlockText = ref('')

const sections = computed(() => sourceSectionRows(props.plan))
const blocks = computed(() => sourceBlockRows(props.plan))
const selectedBlock = computed<SourceBlockRow | null>(
  () => blocks.value.find(item => item.block_id === selectedBlockId.value) || blocks.value[0] || null,
)
const canCreateBlank = computed(() => Boolean(props.descriptor?.provenance.kinds.includes('authored')))
const hasEvidenceOrderIssue = computed(() => Boolean(selectedBlock.value && evidenceOutOfOrder(selectedBlock.value.evidence)))
const textChanged = computed(() => Boolean(selectedBlock.value && editedText.value !== selectedBlock.value.text))
const seeAlsoChanged = computed(() => Boolean(selectedBlock.value && parseSeeAlso(editedSeeAlso.value).join('|') !== selectedBlock.value.see_also_refs.join('|')))

watch(selectedBlock, (block) => {
  editedText.value = block?.text || ''
  editedSeeAlso.value = (block?.see_also_refs || []).join(', ')
}, { immediate: true })

function parseSeeAlso(raw: string): string[] {
  return raw.split(',').map(item => item.trim()).filter(Boolean)
}

function saveBlockText() {
  const block = selectedBlock.value
  if (!block || !textChanged.value || props.disabled) return
  const ops: WorkbenchPatchOp[] = [
    { op: 'set', path: ['source_library', 'blocks', block.index, 'text'], value: editedText.value },
    { op: 'set', path: ['source_library', 'blocks', block.index, 'provenance', 'revision'], value: (block.revision || 1) + 1 },
  ]
  void authoring.applyOps(ops)
}

function saveSeeAlso() {
  const block = selectedBlock.value
  if (!block || !seeAlsoChanged.value || props.disabled) return
  void authoring.applyOps([{
    op: 'set',
    path: ['source_library', 'blocks', block.index, 'see_also_refs'],
    value: parseSeeAlso(editedSeeAlso.value),
  }])
}

function sortEvidence() {
  const block = selectedBlock.value
  if (!block || !hasEvidenceOrderIssue.value || props.disabled) return
  const sorted = [...block.evidence].sort((a, b) => a.page - b.page || a.char_start - b.char_start)
  void authoring.applyOps([{
    op: 'set',
    path: ['source_library', 'blocks', block.index, 'evidence'],
    value: sorted.map(({ index: _index, ...rest }) => rest),
  }])
}

function addAuthoredBlock() {
  if (props.disabled || !newBlockId.value.trim() || !newBlockText.value.trim()) return
  const section = sections.value[0]
  if (!section) return
  const maxOrder = blocks.value
    .filter(block => block.section_ref === `source_section:${section.section_id}`)
    .reduce((max, block) => Math.max(max, block.order), 0)
  void authoring.applyOps([{
    op: 'append',
    path: ['source_library', 'blocks'],
    value: {
      block_id: newBlockId.value.trim(),
      name: newBlockId.value.trim(),
      section_ref: `source_section:${section.section_id}`,
      order: maxOrder + 1,
      text: newBlockText.value,
      provenance: { kind: 'authored', revision: 1 },
    },
  }]).then((ok) => {
    if (ok) {
      selectedBlockId.value = newBlockId.value.trim()
      newBlockId.value = ''
      newBlockText.value = ''
    }
  })
}

const sectionOptions = computed<DfSelectOption[]>(() =>
  sections.value.map(section => ({ value: section.section_id, label: section.title || section.section_id })),
)
</script>

<template>
  <div class="space-y-4 text-xs">
    <section v-if="canCreateBlank" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-3">
      <h4 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchBlankTitle') }}</h4>
      <p class="text-[var(--text-secondary)]">{{ t('importWorkbenchBlankDesc') }}</p>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfField :label="t('importWorkbenchBlankPluginId')">
          <template #default="{ id }">
            <DfInput :id="id" v-model="authoring.blankPluginId.value" :placeholder="t('importWorkbenchBlankPluginIdHint')" />
          </template>
        </DfField>
        <DfField :label="t('importWorkbenchBlankName')">
          <template #default="{ id }">
            <DfInput :id="id" v-model="authoring.blankName.value" />
          </template>
        </DfField>
      </div>
      <DfField :label="t('importWorkbenchBlankText')">
        <template #default="{ id }">
          <DfTextarea :id="id" v-model="authoring.blankText.value" :rows="3" />
        </template>
      </DfField>
      <DfButton size="sm" variant="outline" :loading="authoring.creatingBlank.value" @click="authoring.createBlankAuthored()">
        <FilePlus2 class="h-3.5 w-3.5" />
        <span>{{ t('importWorkbenchBlankCreate') }}</span>
      </DfButton>
    </section>

    <section v-if="blocks.length || sections.length" class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchSourceLibraryTitle') }}</h4>
        <span class="text-[var(--text-muted)]">{{ t('importWorkbenchBlockCount', { count: blocks.length }) }}</span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <DfSelect
          v-model="selectedBlockId"
          size="sm"
          :options="blocks.map(block => ({ value: block.block_id, label: `${block.block_id} (${block.provenance_kind || '?'})` }))"
          :aria-label="t('importWorkbenchSelectBlock')"
        />
        <DfBadge v-if="selectedBlock" variant="info">
          {{ t('importWorkbenchProvenanceLabel', { kind: selectedBlock.provenance_kind || '?', revision: selectedBlock.revision || 1 }) }}
        </DfBadge>
      </div>

      <template v-if="selectedBlock">
        <DfField :label="t('importWorkbenchBlockTextLabel')">
          <template #default="{ id }">
            <DfTextarea :id="id" v-model="editedText" :rows="5" :disabled="disabled || authoring.savingPatch.value" />
          </template>
        </DfField>
        <div class="flex flex-wrap items-center gap-2">
          <DfButton size="xs" variant="primary" :loading="authoring.savingPatch.value" :disabled="disabled || !textChanged" @click="saveBlockText">
            <Save class="h-3.5 w-3.5" />
            <span>{{ t('importWorkbenchSaveBlock') }}</span>
          </DfButton>
          <span class="text-[var(--text-muted)]">{{ t('importWorkbenchRevisionHint') }}</span>
        </div>

        <DfField :label="t('importWorkbenchSeeAlsoLabel')">
          <template #default="{ id }">
            <DfInput :id="id" v-model="editedSeeAlso" :disabled="disabled || authoring.savingPatch.value" />
          </template>
        </DfField>
        <DfButton size="xs" variant="outline" :loading="authoring.savingPatch.value" :disabled="disabled || !seeAlsoChanged" @click="saveSeeAlso">
          {{ t('importWorkbenchSaveSeeAlso') }}
        </DfButton>

        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchEvidenceTitle') }}</span>
            <DfButton size="xs" variant="outline" :disabled="disabled || !hasEvidenceOrderIssue" @click="sortEvidence">
              <SortAsc class="h-3.5 w-3.5" />
              <span>{{ t('importWorkbenchEvidenceSort') }}</span>
            </DfButton>
          </div>
          <DfAlert v-if="hasEvidenceOrderIssue" variant="warning">{{ t('importWorkbenchEvidenceOrderIssue') }}</DfAlert>
          <p v-else-if="!selectedBlock.evidence.length" class="text-[var(--text-secondary)]">
            {{ t('importWorkbenchAuthoredNoEvidence') }}
          </p>
          <ol v-else class="space-y-1 font-mono text-[11px] text-[var(--text-secondary)]">
            <li v-for="row in selectedBlock.evidence" :key="row.index">
              {{ t('importWorkbenchEvidenceRow', { page: row.page, start: row.char_start, end: row.char_end, sha: row.source_sha256.slice(0, 10) }) }}
            </li>
          </ol>
        </div>
      </template>
    </section>

    <section v-if="sections.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-3">
      <h4 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchAddAuthoredBlock') }}</h4>
      <p class="text-[var(--text-secondary)]">{{ t('importWorkbenchSectionHint', { section: sectionOptions[0]?.label || '' }) }}</p>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfField :label="t('importWorkbenchBlockIdLabel')">
          <template #default="{ id }">
            <DfInput :id="id" v-model="newBlockId" :disabled="disabled" />
          </template>
        </DfField>
        <DfField :label="t('importWorkbenchBlockTextLabel')">
          <template #default="{ id }">
            <DfInput :id="id" v-model="newBlockText" :disabled="disabled" />
          </template>
        </DfField>
      </div>
      <DfButton size="xs" variant="outline" :loading="authoring.savingPatch.value" :disabled="disabled || !newBlockId.trim() || !newBlockText.trim()" @click="addAuthoredBlock">
        {{ t('importWorkbenchAddBlock') }}
      </DfButton>
    </section>
  </div>
</template>

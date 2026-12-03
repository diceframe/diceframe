<script setup lang="ts">
import { Check, X } from 'lucide-vue-next'
import GameGlyph from '@/components/icons/GameGlyph.vue'
import type { SheetChangeProposal } from '@/api/sheetProposals'
import { useLocale } from '@/composables/useLocale'
import type { MessageKey } from '@/i18n'

defineProps<{
  proposals: SheetChangeProposal[]
  canApprove: boolean
  busy?: boolean
}>()

const emit = defineEmits<{
  resolve: [proposalId: string, decision: 'approve' | 'reject']
}>()

const { t } = useLocale()

const FIELD_LABEL_KEYS: Record<string, MessageKey> = {
  character_name: 'characterName',
  level: 'level',
  hp: 'hp',
  max_hp: 'maxHp',
  gold: 'initialMoney',
  attributes: 'attributes',
  skills: 'skills',
  equipment: 'equipment',
  inventory: 'inventory',
  key_items: 'keyItems',
  background: 'backgroundStory',
}

function fieldLabel(field: string): string {
  const key = FIELD_LABEL_KEYS[field]
  return key ? t(key) : field
}

/** Lossless view of the fields already visible to this reviewer (no extra query). */
function fullDiff(proposal: SheetChangeProposal): { before: Record<string, unknown>; after: Record<string, unknown> } {
  const before = proposal.before || {}
  const changes = proposal.changes || {}
  const pick = (source: Record<string, unknown>) => (
    Object.fromEntries(proposal.fields.map(field => [field, source[field]]))
  )
  return { before: pick(before), after: pick(changes) }
}

function fullValue(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2) ?? String(value)
  } catch {
    return String(value)
  }
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return String(value)
  if (Array.isArray(value)) {
    const names = value
      .map(item => (typeof item === 'string' ? item : item && typeof item === 'object' && 'name' in item ? String((item as { name?: unknown }).name || '') : ''))
      .filter(Boolean)
    if (names.length) {
      const joined = names.slice(0, 4).join(', ')
      return names.length > 4 ? `${joined} (+${names.length - 4})` : joined
    }
  }
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, v]) => typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean')
      .map(([k, v]) => `${k} ${v}`)
    if (entries.length) {
      const joined = entries.slice(0, 4).join(' · ')
      return entries.length > 4 ? `${joined}…` : joined
    }
  }
  try {
    const text = JSON.stringify(value)
    return text.length > 96 ? `${text.slice(0, 93)}…` : text
  } catch {
    return String(value)
  }
}

function diffRows(proposal: SheetChangeProposal): Array<{ field: string; label: string; before: string; after: string }> {
  const before = proposal.before || {}
  const changes = proposal.changes || {}
  return proposal.fields.map(field => ({
    field,
    label: fieldLabel(field),
    before: formatValue(before[field]),
    after: formatValue(changes[field]),
  }))
}
</script>

<template>
  <div v-if="proposals.length" class="sheet-proposals-section" data-testid="sheet-proposals-list">
    <header class="character-section-head">
      <h2 class="proposal-section-heading"><GameGlyph name="scroll" :size="16" /><span>{{ t('sheetProposalsTitle') }}</span></h2>
      <span>{{ proposals.filter(p => p.status === 'pending').length }}</span>
    </header>
    <div class="current-character-grid">
      <article v-for="prop in proposals" :key="prop.id" class="char-card proposal-card" :class="`status-${prop.status}`">
        <div class="character-name-line">
          <strong>{{ prop.character_name }}</strong>
          <span class="badge proposal-status-badge" :class="`status-${prop.status}`">{{ prop.status === 'pending' ? t('sheetProposalPending') : prop.status === 'approved' ? t('sheetProposalApproved') : t('sheetProposalRejected') }}</span>
        </div>
        <p class="muted">{{ t('sheetProposalFields', { fields: prop.fields.map(fieldLabel).join(', ') }) }}</p>
        <ul class="proposal-diff-list" data-testid="sheet-proposal-diff">
          <li v-for="row in diffRows(prop)" :key="row.field" class="proposal-diff-row">
            <span class="diff-field-tag" :title="row.field">{{ row.label }}</span>
            <span class="diff-before">{{ row.before }}</span>
            <span class="diff-arrow" aria-hidden="true">→</span>
            <strong class="diff-after">{{ row.after }}</strong>
          </li>
        </ul>
        <blockquote v-if="prop.reason" class="proposal-reason">{{ prop.reason }}</blockquote>
        <details class="proposal-full-diff" data-testid="sheet-proposal-full">
          <summary>{{ t('sheetProposalFullDiff') }}</summary>
          <div class="proposal-full-cols">
            <div>
              <small>{{ t('sheetProposalBefore') }}</small>
              <pre>{{ fullValue(fullDiff(prop).before) }}</pre>
            </div>
            <div>
              <small>{{ t('sheetProposalAfter') }}</small>
              <pre>{{ fullValue(fullDiff(prop).after) }}</pre>
            </div>
          </div>
        </details>
        <div v-if="canApprove && prop.status === 'pending'" class="actions">
          <button type="button" class="primary proposal-action-btn" :disabled="busy" @click="emit('resolve', prop.id, 'approve')"><Check :size="14" aria-hidden="true" /><span>{{ t('ok') }}</span></button>
          <button type="button" class="danger proposal-action-btn" :disabled="busy" @click="emit('resolve', prop.id, 'reject')"><X :size="14" aria-hidden="true" /><span>{{ t('cancel') }}</span></button>
        </div>
      </article>
    </div>
  </div>
</template>

<style scoped>
.proposal-section-heading {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.proposal-card {
  border-left: 3px solid var(--df-warning);
}
.proposal-full-diff { font-size: .76rem; color: var(--df-text-secondary); }
.proposal-full-diff summary { cursor: pointer; color: var(--df-accent-strong); }
.proposal-full-cols { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-top: 6px; }
.proposal-full-cols pre { margin: 2px 0 0; max-height: 220px; padding: 8px; overflow: auto; border: 1px solid var(--df-border-soft); border-radius: 7px; background: var(--df-surface-1); font-size: .72rem; white-space: pre-wrap; word-break: break-word; }
.proposal-card.status-approved {
  border-left-color: var(--df-success);
}
.proposal-card.status-rejected {
  border-left-color: var(--df-danger);
}
.proposal-status-badge.status-pending {
  color: var(--df-warning);
  border-color: color-mix(in srgb, var(--df-warning) 45%, var(--df-border-soft));
}
.proposal-status-badge.status-approved {
  color: var(--df-success-strong);
  border-color: color-mix(in srgb, var(--df-success) 45%, var(--df-border-soft));
}
.proposal-status-badge.status-rejected {
  color: var(--df-danger-strong);
  border-color: color-mix(in srgb, var(--df-danger) 45%, var(--df-border-soft));
}
.proposal-diff-list {
  list-style: none;
  margin: 0.45rem 0;
  padding: 0.55rem 0.7rem;
  border: 1px solid var(--df-border-soft);
  border-radius: 8px;
  background: var(--df-surface-2, rgba(255, 255, 255, 0.04));
  font-size: 0.8rem;
  display: grid;
  gap: 0.35rem;
}
.proposal-diff-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.diff-field-tag {
  padding: 1px 7px;
  border-radius: 5px;
  background: var(--df-surface-3);
  color: var(--df-accent-strong);
  font-weight: 700;
  font-size: 0.74rem;
}
.diff-before {
  color: var(--df-text-muted);
  text-decoration: line-through;
}
.diff-arrow {
  color: var(--df-accent);
}
.diff-after {
  color: var(--df-interactive-strong, var(--df-text));
}
.proposal-reason {
  margin: 0.35rem 0 0;
  padding: 6px 10px;
  border-left: 2px solid var(--df-accent);
  background: color-mix(in srgb, var(--df-accent) 7%, transparent);
  border-radius: 0 6px 6px 0;
  color: var(--df-text-secondary);
  font-size: 0.8rem;
}
.proposal-action-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
</style>

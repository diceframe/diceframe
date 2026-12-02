<script setup lang="ts">
import type { SheetChangeProposal } from '@/api/sheetProposals'
import { useLocale } from '@/composables/useLocale'

defineProps<{
  proposals: SheetChangeProposal[]
  canApprove: boolean
  busy?: boolean
}>()

const emit = defineEmits<{
  resolve: [proposalId: string, decision: 'approve' | 'reject']
}>()

const { t } = useLocale()

function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return String(value)
  try {
    const text = JSON.stringify(value)
    return text.length > 96 ? `${text.slice(0, 93)}…` : text
  } catch {
    return String(value)
  }
}

function diffRows(proposal: SheetChangeProposal): Array<{ field: string; before: string; after: string }> {
  const before = proposal.before || {}
  const changes = proposal.changes || {}
  return proposal.fields.map(field => ({
    field,
    before: formatValue(before[field]),
    after: formatValue(changes[field]),
  }))
}
</script>

<template>
  <div v-if="proposals.length" class="sheet-proposals-section" data-testid="sheet-proposals-list">
    <header class="character-section-head">
      <h2>{{ t('sheetProposalsTitle') }}</h2>
      <span>{{ proposals.filter(p => p.status === 'pending').length }}</span>
    </header>
    <div class="current-character-grid">
      <article v-for="prop in proposals" :key="prop.id" class="char-card">
        <div class="character-name-line">
          <strong>{{ prop.character_name }}</strong>
          <span class="badge">{{ prop.status === 'pending' ? t('sheetProposalPending') : prop.status === 'approved' ? t('sheetProposalApproved') : t('sheetProposalRejected') }}</span>
        </div>
        <p class="muted">{{ t('sheetProposalFields', { fields: prop.fields.join(', ') }) }}</p>
        <ul class="proposal-diff-list" data-testid="sheet-proposal-diff">
          <li v-for="row in diffRows(prop)" :key="row.field">
            <code>{{ row.field }}</code>:
            <span class="diff-before">{{ row.before }}</span>
            →
            <strong class="diff-after">{{ row.after }}</strong>
          </li>
        </ul>
        <p v-if="prop.reason">{{ prop.reason }}</p>
        <div v-if="canApprove && prop.status === 'pending'" class="actions">
          <button type="button" class="primary" :disabled="busy" @click="emit('resolve', prop.id, 'approve')">{{ t('ok') }}</button>
          <button type="button" class="danger" :disabled="busy" @click="emit('resolve', prop.id, 'reject')">{{ t('cancel') }}</button>
        </div>
      </article>
    </div>
  </div>
</template>

<style scoped>
.proposal-diff-list {
  list-style: none;
  margin: 0.35rem 0;
  padding: 0.45rem 0.6rem;
  border-radius: 6px;
  background: var(--df-surface-2, rgba(255, 255, 255, 0.04));
  font-size: 0.8rem;
  display: grid;
  gap: 0.25rem;
}
.proposal-diff-list code {
  font-weight: 600;
}
.diff-before {
  color: var(--df-text-muted);
  text-decoration: line-through;
}
.diff-after {
  color: var(--df-interactive-strong, var(--df-text));
}
</style>

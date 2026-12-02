<script setup lang="ts">
import { computed, ref } from 'vue'
import { Copy, Download, Eye, EyeOff, Trash2, Upload } from 'lucide-vue-next'
import GameGlyph from '@/components/icons/GameGlyph.vue'
import { playerPassportApi } from '@/api/sheetProposals'
import { useConfirm } from '@/composables/useConfirm'
import { useLocale } from '@/composables/useLocale'
import { useToast } from '@/composables/useToast'
import {
  deleteLocalCard,
  exportLocalCardJson,
  getStoredPlayerPassport,
  importLocalCardJson,
  listLocalCards,
  setStoredPlayerPassport,
  type LocalVaultCard,
  type StoredPlayerPassport,
} from '@/utils/localCardVault'

const props = defineProps<{
  cards: LocalVaultCard[]
  busy?: boolean
}>()

const emit = defineEmits<{
  'update:cards': [cards: LocalVaultCard[]]
  passportChanged: []
}>()

const { t } = useLocale()
const toast = useToast()
const { confirm } = useConfirm()

const activePassport = ref<StoredPlayerPassport | null>(getStoredPlayerPassport())
const passportImportInput = ref('')
const revealPassport = ref(false)
const localBusy = ref(false)

const maskedToken = computed(() => {
  const token = activePassport.value?.token || ''
  if (!token) return ''
  if (revealPassport.value || token.length <= 12) return token
  return `${token.slice(0, 6)}••••••••${token.slice(-4)}`
})

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err || t('operationFailed'))
}

function downloadLocalVaultCard(card: LocalVaultCard) {
  const blob = new Blob([exportLocalCardJson(card)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `${(card.character_name || 'character').replace(/[^\w\u4e00-\u9fa5-]+/g, '_')}.json`
  link.click()
  URL.revokeObjectURL(url)
}

function removeLocalVaultCard(id: string) {
  try {
    deleteLocalCard(id)
    emit('update:cards', listLocalCards())
    toast.success(t('removed'))
  } catch (cause: unknown) {
    toast.error(errorMessage(cause))
  }
}

async function importLocalVaultFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  try {
    if (file.size > 2 * 1024 * 1024) throw new Error(t('importFailed'))
    importLocalCardJson(await file.text())
    emit('update:cards', listLocalCards())
    toast.success(t('localVaultImported'))
  } catch (cause: unknown) {
    toast.error(errorMessage(cause))
  } finally {
    input.value = ''
  }
}

async function createPlayerPassport() {
  localBusy.value = true
  try {
    const res = await playerPassportApi.issue(t('playerSlot'))
    setStoredPlayerPassport(res.passport)
    activePassport.value = res.passport
    revealPassport.value = false
    toast.success(t('playerPassportIssued'))
    emit('passportChanged')
  } catch (cause: unknown) {
    toast.error(errorMessage(cause))
  } finally {
    localBusy.value = false
  }
}

async function importPlayerPassport() {
  const token = passportImportInput.value.trim()
  if (!token) return
  localBusy.value = true
  try {
    const res = await playerPassportApi.verify(token)
    const saved: StoredPlayerPassport = { token, ...res.passport }
    setStoredPlayerPassport(saved)
    activePassport.value = saved
    passportImportInput.value = ''
    revealPassport.value = false
    toast.success(t('playerPassportApplied'))
    emit('passportChanged')
  } catch (cause: unknown) {
    toast.error(errorMessage(cause))
  } finally {
    localBusy.value = false
  }
}

async function copyPassportToken() {
  const token = activePassport.value?.token
  if (!token || !navigator.clipboard?.writeText) return
  try {
    await navigator.clipboard.writeText(token)
    toast.success(t('playerPassportApplied'))
  } catch {
    toast.error(t('operationFailed'))
  }
}

async function clearPlayerPassport() {
  const ok = await confirm({
    title: t('clearPlayerPassport'),
    content: t('localCardVaultHint'),
    positiveText: t('clearPlayerPassport'),
    type: 'warning',
  })
  if (!ok) return
  setStoredPlayerPassport(null)
  activePassport.value = null
  revealPassport.value = false
  emit('passportChanged')
}
</script>

<template>
  <details class="local-vault-panel df-ornate-card" data-testid="local-vault-panel">
    <summary class="local-vault-summary">
      <span class="df-glyph-badge is-sm"><GameGlyph name="passport" :size="15" /></span>
      <span class="local-vault-title">{{ t('localCardVaultTitle', { count: props.cards.length }) }}</span>
      <span v-if="activePassport" class="local-vault-status-dot">{{ activePassport.scope }}</span>
    </summary>
    <div class="local-vault-body">
      <p class="muted">{{ t('localCardVaultHint') }}</p>
      <div class="actions">
        <label class="content-button local-vault-icon-btn">
          <Upload :size="14" aria-hidden="true" />
          <span>{{ t('importLocalVaultJson') }}</span>
          <input data-testid="local-vault-file-input" type="file" accept=".json,application/json" hidden @change="importLocalVaultFile">
        </label>
        <button v-if="!activePassport" type="button" class="local-vault-icon-btn" :disabled="busy || localBusy" @click="createPlayerPassport"><GameGlyph name="passport" :size="14" /><span>{{ t('issuePlayerPassport') }}</span></button>
        <button v-else type="button" class="local-vault-icon-btn" :disabled="busy || localBusy" @click="clearPlayerPassport">{{ t('clearPlayerPassport') }}</button>
      </div>
      <div v-if="activePassport" class="passport-box">
        <small class="passport-active-label"><span class="passport-live-dot" aria-hidden="true" />{{ t('playerPassportActive', { scope: activePassport.scope }) }}</small>
        <div class="passport-token-row">
          <code data-testid="passport-token-display">{{ maskedToken }}</code>
          <button type="button" class="local-vault-icon-btn" :aria-pressed="revealPassport" @click="revealPassport = !revealPassport">
            <EyeOff v-if="revealPassport" :size="14" aria-hidden="true" />
            <Eye v-else :size="14" aria-hidden="true" />
          </button>
          <button type="button" class="local-vault-icon-btn" @click="copyPassportToken"><Copy :size="14" aria-hidden="true" /><span>{{ t('copyBotApiToken') }}</span></button>
        </div>
      </div>
      <div v-else class="passport-import-row">
        <input v-model="passportImportInput" :placeholder="t('playerPassportPlaceholder')">
        <button type="button" :disabled="busy || localBusy || !passportImportInput.trim()" @click="importPlayerPassport">{{ t('applyPlayerPassport') }}</button>
      </div>
      <div v-if="props.cards.length" class="current-character-grid">
        <article v-for="vc in props.cards" :key="vc.id" class="char-card local-vault-card">
          <div class="character-name-line">
            <span class="df-glyph-badge is-sm"><GameGlyph name="cards" :size="14" /></span>
            <strong>{{ vc.character_name }}</strong>
            <span class="badge">{{ t('localCardVaultTag') }}</span>
          </div>
          <p v-if="vc.race || vc.class" class="muted">{{ [vc.race, vc.class].filter(Boolean).join(' · ') }}</p>
          <div class="actions">
            <button type="button" class="local-vault-icon-btn" @click="downloadLocalVaultCard(vc)"><Download :size="13" aria-hidden="true" /><span>{{ t('exportJson') }}</span></button>
            <button type="button" class="danger local-vault-icon-btn" @click="removeLocalVaultCard(vc.id)"><Trash2 :size="13" aria-hidden="true" /><span>{{ t('remove') }}</span></button>
          </div>
        </article>
      </div>
    </div>
  </details>
</template>

<style scoped>
.local-vault-panel {
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-lg, 12px);
  background: linear-gradient(180deg, color-mix(in srgb, var(--df-surface-2) 86%, transparent), var(--df-surface-1));
  overflow: hidden;
}
.local-vault-summary {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 14px;
  cursor: pointer;
  list-style: none;
  font-weight: 700;
}
.local-vault-summary::-webkit-details-marker { display: none; }
.local-vault-title { font-size: 0.92rem; color: var(--df-text); }
.local-vault-status-dot {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--df-success) 45%, var(--df-border-soft));
  background: color-mix(in srgb, var(--df-success) 14%, transparent);
  color: var(--df-success-strong);
  font-size: 11px;
  font-weight: 600;
}
.local-vault-body {
  display: grid;
  gap: 10px;
  padding: 0 14px 14px;
}
.local-vault-icon-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.passport-box {
  display: grid;
  gap: 6px;
  padding: 10px 12px;
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-md, 8px);
  background: var(--df-control-bg);
}
.passport-active-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--df-success-strong);
}
.passport-live-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: var(--df-success-strong);
}
.passport-token-row {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  flex-wrap: wrap;
}
.passport-import-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.passport-import-row input {
  flex: 1 1 220px;
  min-width: 0;
}
.local-vault-card .character-name-line {
  display: flex;
  align-items: center;
  gap: 8px;
}
</style>

<script setup lang="ts">
import { computed, ref } from 'vue'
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
  <details class="local-vault-panel" data-testid="local-vault-panel">
    <summary>{{ t('localCardVaultTitle', { count: props.cards.length }) }}</summary>
    <p class="muted">{{ t('localCardVaultHint') }}</p>
    <div class="actions">
      <label class="content-button">
        {{ t('importLocalVaultJson') }}
        <input data-testid="local-vault-file-input" type="file" accept=".json,application/json" hidden @change="importLocalVaultFile">
      </label>
      <button v-if="!activePassport" type="button" :disabled="busy || localBusy" @click="createPlayerPassport">{{ t('issuePlayerPassport') }}</button>
      <button v-else type="button" :disabled="busy || localBusy" @click="clearPlayerPassport">{{ t('clearPlayerPassport') }}</button>
    </div>
    <div v-if="activePassport" class="passport-box">
      <small>{{ t('playerPassportActive', { scope: activePassport.scope }) }}</small>
      <div class="passport-token-row">
        <code data-testid="passport-token-display">{{ maskedToken }}</code>
        <button type="button" @click="revealPassport = !revealPassport">{{ revealPassport ? '🙈' : '👁' }}</button>
        <button type="button" @click="copyPassportToken">{{ t('copyBotApiToken') }}</button>
      </div>
    </div>
    <div v-else class="passport-import-row">
      <input v-model="passportImportInput" :placeholder="t('playerPassportPlaceholder')">
      <button type="button" :disabled="busy || localBusy || !passportImportInput.trim()" @click="importPlayerPassport">{{ t('applyPlayerPassport') }}</button>
    </div>
    <div v-if="props.cards.length" class="current-character-grid">
      <article v-for="vc in props.cards" :key="vc.id" class="char-card">
        <div class="character-name-line">
          <strong>{{ vc.character_name }}</strong>
          <span class="badge">{{ t('localCardVaultTag') }}</span>
        </div>
        <p class="muted">{{ vc.race }} {{ vc.class }}</p>
        <div class="actions">
          <button type="button" @click="downloadLocalVaultCard(vc)">{{ t('exportJson') }}</button>
          <button type="button" class="danger" @click="removeLocalVaultCard(vc.id)">{{ t('remove') }}</button>
        </div>
      </article>
    </div>
  </details>
</template>

<style scoped>
.passport-token-row {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  flex-wrap: wrap;
}
</style>

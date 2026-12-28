<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Copy, Download, Eye, EyeOff, KeyRound, Plus, ShieldCheck, Trash2, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { charactersApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { copyToClipboard, downloadBlob } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import {
  deleteLocalCard,
  exportLocalCardJson,
  getStoredPlayerPassport,
  importLocalCardJson,
  listLocalCards,
  saveLocalCard,
  setStoredPlayerPassport,
  type LocalVaultCard,
  type StoredPlayerPassport,
} from '@/utils/localCardVault'

const props = withDefaults(defineProps<{
  compact?: boolean
}>(), {
  compact: false,
})

const emit = defineEmits<{
  'vault-changed': [cards: LocalVaultCard[]]
  'passport-changed': [passport: StoredPlayerPassport | null]
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const cards = ref<LocalVaultCard[]>([])
const newName = ref('')
const newRole = ref('')
const passport = ref<StoredPlayerPassport | null>(null)
const passportAlias = ref('')
const passportImportToken = ref('')
const revealPassport = ref(false)
const passportBusy = ref(false)
const confirmClear = ref(false)
const importInput = ref<HTMLInputElement | null>(null)

const maskedToken = computed(() => {
  const tok = passport.value?.token || ''
  if (!tok) return ''
  if (revealPassport.value || tok.length <= 12) return tok
  return `${tok.slice(0, 6)}••••••••${tok.slice(-4)}`
})

function loadVault() {
  cards.value = listLocalCards()
  passport.value = getStoredPlayerPassport()
  if (passport.value?.label) passportAlias.value = passport.value.label
}

function addLocalCard() {
  if (!newName.value.trim()) return
  try {
    saveLocalCard({
      character_name: newName.value.trim(),
      class: newRole.value.trim(),
    })
    newName.value = ''
    newRole.value = ''
    cards.value = listLocalCards()
    emit('vault-changed', cards.value)
    toast.success(t('characterSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

function removeCard(id: string) {
  try {
    deleteLocalCard(id)
    cards.value = listLocalCards()
    emit('vault-changed', cards.value)
    toast.success(t('removed'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

function exportSingleCard(card: LocalVaultCard) {
  const blob = new Blob([exportLocalCardJson(card)], { type: 'application/json' })
  const safeName = (card.character_name || 'character').replace(/[^\w\u4e00-\u9fa5-]+/g, '_')
  downloadBlob(blob, `${safeName}.json`)
}

function exportAllCards() {
  const blob = new Blob([JSON.stringify({ version: 1, cards: cards.value }, null, 2)], { type: 'application/json' })
  downloadBlob(blob, 'diceframe-local-vault.json')
}

async function importVaultFile(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  try {
    const text = await file.text()
    const parsed = JSON.parse(text) as unknown
    if (Array.isArray(parsed)) {
      let count = 0
      for (const item of parsed) {
        if (item && typeof item === 'object') {
          importLocalCardJson(JSON.stringify(item))
          count += 1
        }
      }
      if (!count) throw new Error(t('invalidJsonFile'))
    } else if (parsed && typeof parsed === 'object' && Array.isArray((parsed as { cards?: unknown[] }).cards)) {
      const list = (parsed as { cards: unknown[] }).cards
      let count = 0
      for (const item of list) {
        if (item && typeof item === 'object') {
          importLocalCardJson(JSON.stringify(item))
          count += 1
        }
      }
      if (!count) throw new Error(t('invalidJsonFile'))
    } else {
      importLocalCardJson(text)
    }
    cards.value = listLocalCards()
    emit('vault-changed', cards.value)
    toast.success(t('localVaultImported'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    input.value = ''
  }
}

async function issuePassport() {
  const label = passportAlias.value.trim() || t('player')
  passportBusy.value = true
  try {
    const res = await charactersApi.issuePassport(label)
    const raw = (res.passport && typeof res.passport === 'object' ? res.passport : {}) as Record<string, unknown>
    const token = String(res.token || raw.token || '')
    if (!token) throw new Error(t('requestFailed'))
    const saved: StoredPlayerPassport = {
      token,
      scope: String(raw.scope || ''),
      passport_id: String(raw.passport_id || raw.id || ''),
      label: String(raw.label || label),
    }
    setStoredPlayerPassport(saved)
    passport.value = saved
    revealPassport.value = false
    confirmClear.value = false
    emit('passport-changed', saved)
    toast.success(t('playerPassportIssued'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    passportBusy.value = false
  }
}

async function applyPassportToken() {
  const token = passportImportToken.value.trim()
  if (!token) return
  passportBusy.value = true
  try {
    const res = await charactersApi.verifyPassport(token)
    const raw = (res.passport && typeof res.passport === 'object' ? res.passport : {}) as Record<string, unknown>
    const saved: StoredPlayerPassport = {
      token,
      scope: String(raw.scope || ''),
      passport_id: String(raw.passport_id || raw.id || ''),
      label: String(raw.label || ''),
    }
    setStoredPlayerPassport(saved)
    passport.value = saved
    passportImportToken.value = ''
    revealPassport.value = false
    confirmClear.value = false
    emit('passport-changed', saved)
    toast.success(t('playerPassportApplied'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    passportBusy.value = false
  }
}

async function copyPassportToken() {
  const tok = passport.value?.token
  if (!tok) return
  if (await copyToClipboard(tok)) toast.success(t('copied'))
}

function clearPassport() {
  setStoredPlayerPassport(null)
  passport.value = null
  revealPassport.value = false
  confirmClear.value = false
  emit('passport-changed', null)
}

function reload() {
  loadVault()
}

defineExpose({ reload })
onMounted(loadVault)
</script>

<template>
  <div :class="props.compact ? 'space-y-3' : 'grid grid-cols-1 lg:grid-cols-[minmax(0,1.4fr)_minmax(280px,1fr)] gap-4 items-start'">
    <!-- Local Browser Card Vault -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
      <input ref="importInput" type="file" accept=".json,application/json" class="hidden" @change="importVaultFile" />
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('localCardVaultTitle', { count: cards.length }) }}</h3>
        <div class="flex gap-1.5">
          <DfButton size="xs" variant="outline" @click="importInput?.click()">
            <Upload class="h-3.5 w-3.5" /><span>{{ t('importLocalVaultJson') }}</span>
          </DfButton>
          <DfButton v-if="!props.compact" size="xs" variant="outline" :disabled="!cards.length" @click="exportAllCards">
            <Download class="h-3.5 w-3.5" /><span>{{ t('export') }}</span>
          </DfButton>
        </div>
      </div>
      <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('localCardVaultHint') }}</p>

      <div v-if="!props.compact" class="flex flex-wrap gap-2">
        <DfInput v-model="newName" :placeholder="t('characterNamePlaceholder')" class="flex-1 min-w-[160px]" />
        <DfInput v-model="newRole" :placeholder="t('classRole')" class="w-40" />
        <DfButton size="sm" variant="primary" :disabled="!newName.trim()" @click="addLocalCard">
          <Plus class="h-3.5 w-3.5" /><span>{{ t('newCharacterCard') }}</span>
        </DfButton>
      </div>

      <div v-if="cards.length" class="space-y-2 max-h-56 overflow-y-auto pr-0.5">
        <article
          v-for="c in cards"
          :key="c.id"
          class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3 py-2 flex items-center justify-between gap-2"
        >
          <div class="min-w-0">
            <div class="flex items-center gap-1.5">
              <strong class="text-xs font-bold text-[var(--text-primary)] truncate">{{ c.character_name }}</strong>
              <span class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10px] font-medium text-[var(--accent-strong)] shrink-0">
                {{ t('localCardVaultTag') }}
              </span>
            </div>
            <small class="text-[11px] text-[var(--text-muted)]">
              {{ [c.race, c.class].filter(Boolean).join(' · ') || new Date(c.updated_at).toISOString().slice(0, 10) }}
            </small>
          </div>
          <div class="flex items-center gap-1 shrink-0">
            <DfButton size="xs" variant="outline" :title="`${t('export')} ${c.character_name || c.name || ''}`" :aria-label="`${t('export')} ${c.character_name || c.name || ''}`" @click="exportSingleCard(c)"><Download class="h-3.5 w-3.5" /></DfButton>
            <DfButton size="xs" variant="danger" :title="`${t('delete')} ${c.character_name || c.name || c.id}`" :aria-label="`${t('delete')} ${c.character_name || c.name || c.id}`" @click="removeCard(c.id)"><Trash2 class="h-3.5 w-3.5" /></DfButton>
          </div>
        </article>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)] text-center py-4">{{ t('noSharedCards') }}</p>
    </section>

    <!-- Player Passport -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <ShieldCheck class="h-4 w-4 text-[var(--accent-strong)]" />
          <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('playerPassport') }}</h3>
        </div>
        <span
          v-if="passport?.scope"
          class="px-2 py-0.5 rounded-full bg-[var(--success-soft)] text-[10.5px] font-mono text-[var(--success)]"
        >
          {{ passport.scope }}
        </span>
      </div>

      <template v-if="passport">
        <div class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-3 space-y-2.5 text-xs">
          <div class="flex items-center justify-between gap-2">
            <strong class="text-[var(--accent-strong)] truncate">{{ passport.label || passport.scope }}</strong>
            <span class="text-[11px] text-[var(--success)]">{{ t('playerPassportActive', { scope: passport.scope || passport.passport_id }) }}</span>
          </div>
          <code data-testid="passport-token-display" class="block font-mono text-[11px] text-[var(--text-primary)] break-all select-all">
            {{ maskedToken }}
          </code>
          <div class="flex flex-wrap items-center gap-1.5 pt-1">
            <DfButton size="xs" variant="outline" :aria-pressed="revealPassport" :title="revealPassport ? t('hideSecret') : t('showSecret')" :aria-label="revealPassport ? t('hideSecret') : t('showSecret')" @click="revealPassport = !revealPassport">
              <EyeOff v-if="revealPassport" class="h-3 w-3" />
              <Eye v-else class="h-3 w-3" />
            </DfButton>
            <DfButton size="xs" variant="outline" @click="copyPassportToken">
              <Copy class="h-3 w-3" /><span>{{ t('copy') }}</span>
            </DfButton>
            <DfButton v-if="!confirmClear" size="xs" variant="danger" @click="confirmClear = true">
              <Trash2 class="h-3 w-3" /><span>{{ t('clearPlayerPassport') }}</span>
            </DfButton>
            <template v-else>
              <DfButton size="xs" variant="danger" @click="clearPassport">{{ t('confirm') }}</DfButton>
              <DfButton size="xs" variant="ghost" @click="confirmClear = false">{{ t('cancel') }}</DfButton>
            </template>
          </div>
        </div>
      </template>

      <template v-else>
        <div class="flex flex-col sm:flex-row gap-2">
          <DfInput v-model="passportAlias" :placeholder="t('cardPassportAliasPlaceholder')" class="flex-1" :disabled="passportBusy" />
          <DfButton size="sm" variant="primary" :loading="passportBusy" @click="issuePassport">
            <KeyRound class="h-3.5 w-3.5" /><span>{{ t('issuePlayerPassport') }}</span>
          </DfButton>
        </div>
        <div class="flex flex-col sm:flex-row gap-2">
          <DfInput
            v-model="passportImportToken"
            :placeholder="t('playerPassportPlaceholder')"
            class="flex-1"
            :disabled="passportBusy"
            @keydown.enter.prevent="applyPassportToken"
          />
          <DfButton size="sm" variant="outline" :loading="passportBusy" :disabled="!passportImportToken.trim()" @click="applyPassportToken">
            <span>{{ t('applyPlayerPassport') }}</span>
          </DfButton>
        </div>
      </template>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Copy, Download, KeyRound, Plus, ShieldCheck, Trash2, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { charactersApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { copyToClipboard, downloadBlob } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

interface LocalCard {
  id: string
  character_name: string
  race?: string
  class?: string
  rule_id?: string
  background?: string
  updated_at: string
}

interface PlayerPassport {
  id: string
  alias: string
  token: string
  issued_at: string
}

const VAULT_KEY = 'df_v3_local_card_vault'
const PASSPORT_KEY = 'df_v3_player_passport'

const { t } = useAppLocale()
const toast = useToastStore()

const cards = ref<LocalCard[]>([])
const newName = ref('')
const newRole = ref('')
const passport = ref<PlayerPassport | null>(null)
const passportAlias = ref('')
const importInput = ref<HTMLInputElement | null>(null)

function loadVault() {
  try {
    const raw = localStorage.getItem(VAULT_KEY)
    cards.value = raw ? (JSON.parse(raw) as LocalCard[]) : []
  } catch { cards.value = [] }
  try {
    const rawP = localStorage.getItem(PASSPORT_KEY)
    passport.value = rawP ? (JSON.parse(rawP) as PlayerPassport) : null
    if (passport.value) passportAlias.value = passport.value.alias
  } catch { passport.value = null }
}

function saveVault() {
  try { localStorage.setItem(VAULT_KEY, JSON.stringify(cards.value)) } catch { /* ignore */ }
}

function addLocalCard() {
  if (!newName.value.trim()) return
  cards.value.unshift({
    id: `local_${Date.now().toString(36)}`,
    character_name: newName.value.trim(),
    class: newRole.value.trim(),
    updated_at: new Date().toISOString(),
  })
  newName.value = ''
  newRole.value = ''
  saveVault()
  toast.success(t('characterSaved'))
}

function removeCard(id: string) {
  cards.value = cards.value.filter(c => c.id !== id)
  saveVault()
}

function exportVault() {
  const blob = new Blob([JSON.stringify({ version: 1, cards: cards.value }, null, 2)], { type: 'application/json' })
  downloadBlob(blob, 'diceframe-local-vault.json')
}

async function importVault(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  try {
    const text = await file.text()
    const parsed = JSON.parse(text) as { cards?: unknown[] } | unknown[]
    const rawIncoming = Array.isArray(parsed) ? parsed : Array.isArray(parsed?.cards) ? parsed.cards : []
    const incoming = rawIncoming.filter((c): c is Partial<LocalCard> => Boolean(c && typeof c === 'object'))
    if (!incoming.length) throw new Error(t('invalidJsonFile'))
    cards.value = [...incoming.map((c, i) => ({
      id: typeof c.id === 'string' && c.id ? c.id : `local_${Date.now().toString(36)}_${i}`,
      character_name: typeof c.character_name === 'string' && c.character_name.trim() ? c.character_name.trim() : t('player'),
      race: typeof c.race === 'string' ? c.race : undefined,
      class: typeof c.class === 'string' ? c.class : undefined,
      rule_id: typeof c.rule_id === 'string' ? c.rule_id : undefined,
      background: typeof c.background === 'string' ? c.background : undefined,
      updated_at: typeof c.updated_at === 'string' ? c.updated_at : new Date().toISOString(),
    })), ...cards.value]
    saveVault()
    toast.success(t('importSuccess'))
  } catch {
    toast.error(t('invalidJsonFile'))
  } finally {
    ;(e.target as HTMLInputElement).value = ''
  }
}

async function issuePassport() {
  const alias = passportAlias.value.trim() || t('player')
  try {
    const res = await charactersApi.issuePassport(alias)
    const token = String(res.token || (res.passport as Record<string, unknown> | undefined)?.token || '')
    if (!token) throw new Error('Passport token missing')
    passport.value = {
      id: String((res.passport as Record<string, unknown> | undefined)?.id || `pp_${Date.now().toString(36)}`),
      alias,
      token,
      issued_at: new Date().toISOString(),
    }
    try { localStorage.setItem(PASSPORT_KEY, JSON.stringify(passport.value)) } catch { /* ignore */ }
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function copyPassport() {
  if (!passport.value) return
  if (await copyToClipboard(JSON.stringify(passport.value))) toast.success(t('copied'))
}

function clearPassport() {
  passport.value = null
  try { localStorage.removeItem(PASSPORT_KEY) } catch { /* ignore */ }
}

onMounted(loadVault)
</script>

<template>
  <div class="grid grid-cols-1 lg:grid-cols-[minmax(0,1.4fr)_minmax(280px,1fr)] gap-4 items-start">
    <!-- Local Browser Card Vault -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-4">
      <input ref="importInput" type="file" accept=".json,application/json" class="hidden" @change="importVault" />
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('localCardVault') }} ({{ cards.length }})</h3>
        <div class="flex gap-1.5">
          <DfButton size="xs" variant="outline" @click="importInput?.click()"><Upload class="h-3.5 w-3.5" /><span>{{ t('import') }}</span></DfButton>
          <DfButton size="xs" variant="outline" :disabled="!cards.length" @click="exportVault"><Download class="h-3.5 w-3.5" /><span>{{ t('export') }}</span></DfButton>
        </div>
      </div>

      <div class="flex flex-wrap gap-2">
        <DfInput v-model="newName" :placeholder="t('characterNamePlaceholder')" class="flex-1 min-w-[160px]" />
        <DfInput v-model="newRole" :placeholder="t('classRole')" class="w-40" />
        <DfButton size="sm" variant="primary" :disabled="!newName.trim()" @click="addLocalCard"><Plus class="h-3.5 w-3.5" /><span>{{ t('newCharacterCard') }}</span></DfButton>
      </div>

      <div v-if="cards.length" class="space-y-2">
        <article
          v-for="c in cards"
          :key="c.id"
          class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3 py-2.5 flex items-center justify-between gap-2"
        >
          <div class="min-w-0">
            <strong class="block text-xs font-bold text-[var(--text-primary)] truncate">{{ c.character_name }}</strong>
            <small class="text-[11px] text-[var(--text-muted)]">{{ [c.race, c.class].filter(Boolean).join(' · ') || c.updated_at.slice(0, 10) }}</small>
          </div>
          <DfButton size="xs" variant="danger" @click="removeCard(c.id)"><Trash2 class="h-3.5 w-3.5" /></DfButton>
        </article>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)] text-center py-8">{{ t('noSharedCards') }}</p>
    </section>

    <!-- Player Passport -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
      <div class="flex items-center gap-2">
        <ShieldCheck class="h-4 w-4 text-[var(--accent-strong)]" />
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('playerPassport') }}</h3>
      </div>
      <div class="flex gap-2">
        <DfInput v-model="passportAlias" :placeholder="t('cardPassportAliasPlaceholder')" class="flex-1" />
        <DfButton size="sm" variant="primary" @click="issuePassport"><KeyRound class="h-3.5 w-3.5" /><span>{{ t('cardPassportIssue') }}</span></DfButton>
      </div>
      <div v-if="passport" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 p-3 space-y-2 text-xs">
        <div class="flex items-center justify-between">
          <strong class="text-[var(--accent-strong)]">{{ passport.alias }}</strong>
          <span class="font-mono text-[10.5px] text-[var(--text-muted)]">{{ passport.issued_at.slice(0, 10) }}</span>
        </div>
        <code class="block font-mono text-[11px] text-[var(--text-primary)] break-all select-all">{{ passport.token }}</code>
        <div class="flex gap-1.5 pt-1">
          <DfButton size="xs" variant="outline" @click="copyPassport"><Copy class="h-3 w-3" /><span>{{ t('copy') }}</span></DfButton>
          <DfButton size="xs" variant="danger" @click="clearPassport"><Trash2 class="h-3 w-3" /><span>{{ t('delete') }}</span></DfButton>
        </div>
      </div>
    </section>
  </div>
</template>

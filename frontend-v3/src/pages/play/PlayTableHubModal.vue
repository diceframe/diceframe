<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Bot, Compass, Copy, Flame, MessageSquare, Moon, Send, Settings2, Sparkles, Sun, Swords, Users } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { copyToClipboard } from '@/lib/browser'
import type { GameDetail, PlayerSeat, PrivateMessage } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

type HubTab = 'combat' | 'rest' | 'talk' | 'seats' | 'travel' | 'prefs'

const props = defineProps<{
  open: boolean
  initialTab?: HubTab
  gameKey: string
  game: GameDetail | null
  players: PlayerSeat[]
}>()

const emit = defineEmits<{
  close: []
  refresh: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const activeTab = ref<HubTab>('combat')
const loading = ref(false)
const busy = ref(false)

const availableActions = ref<Array<{ id?: string; label?: string; kind?: string; description?: string }>>([])
const combatState = ref<Record<string, unknown> | null>(null)
const spells = ref<Array<Record<string, unknown>>>([])
const spellSlots = ref<Record<string, unknown>>({})
const talkMessages = ref<Array<{ id?: string; speaker?: string; text?: string; at?: string }>>([])
const privateEntries = ref<PrivateMessage[]>([])
const talkDraft = ref('')
const privateDraft = ref('')
const privateRecipient = ref('')
const prefs = ref<Record<string, unknown>>({})
const roomPassword = ref('')
const travelOptions = ref<Array<Record<string, unknown>>>([])
const partyBackstory = ref('')
const contextTrace = ref<Record<string, unknown> | null>(null)
const awayStates = ref<Record<string, boolean>>({})
const gmCmdInput = ref('')
const travelSupported = computed(() => Boolean((props.game as Record<string, unknown> | null)?.travel_enabled ?? (props.game?.ruleset_runtime as Record<string, unknown> | undefined)?.travel))

async function runGmCommand() {
  if (!gmCmdInput.value.trim()) return
  busy.value = true
  try {
    await gamesApi.gmCommand(props.gameKey, gmCmdInput.value.trim())
    gmCmdInput.value = ''
    toast.success(t('settingsSaved'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

const gmTitle = computed(() => String((props.game?.rule_meta as Record<string, unknown> | undefined)?.gm_title || t('gmRole')))
const primaryUserId = computed(() => props.players?.[0]?.user_id || '')

function syncAwayStates() {
  const next: Record<string, boolean> = {}
  for (const p of props.players || []) {
    const rec = p as unknown as Record<string, unknown>
    next[p.user_id] = Boolean(rec.away || rec.is_away || (p.control as Record<string, unknown> | undefined)?.away)
  }
  awayStates.value = next
}

async function loadTabData() {
  if (!props.gameKey || !props.open) return
  loading.value = true
  try {
    if (activeTab.value === 'combat') {
      const res = await gamesApi.availableActions(props.gameKey) as Record<string, unknown>
      const gp = (res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : {}) as Record<string, unknown>
      combatState.value = (gp.combat && typeof gp.combat === 'object' ? gp.combat : res.combat || null) as Record<string, unknown> | null
      const rawActs = Array.isArray(res.actions)
        ? res.actions
        : Array.isArray((res.available_actions as Record<string, unknown> | undefined)?.combat)
          ? ((res.available_actions as Record<string, unknown>).combat as Array<Record<string, unknown>>)
          : []
      availableActions.value = rawActs as Array<{ id?: string; label?: string; kind?: string; description?: string }>
    } else if (activeTab.value === 'rest' && primaryUserId.value) {
      const sp = await gamesApi.characterSpells(props.gameKey, primaryUserId.value).catch(() => ({} as Record<string, unknown>))
      const rawList = Array.isArray(sp.spells) ? sp.spells : Array.isArray(sp.prepared) ? sp.prepared : []
      const cantrips = Array.isArray(sp.cantrips) ? sp.cantrips.map((x: unknown) => typeof x === 'string' ? { name: x, level: 0 } : x as Record<string, unknown>) : []
      const leveled = Array.isArray(sp.leveled_spells) ? sp.leveled_spells.map((x: unknown) => typeof x === 'string' ? { name: x } : x as Record<string, unknown>) : []
      spells.value = rawList.length ? (rawList as Array<Record<string, unknown>>) : [...cantrips, ...leveled]
      spellSlots.value = (sp.slots && typeof sp.slots === 'object' ? sp.slots : {}) as Record<string, unknown>
    } else if (activeTab.value === 'talk') {
      if (!privateRecipient.value && primaryUserId.value) privateRecipient.value = primaryUserId.value
      const [sp, tt, pl] = await Promise.allSettled([
        gamesApi.tableSpeech(props.gameKey),
        gamesApi.tableTalk(props.gameKey),
        gamesApi.privateLog(props.gameKey),
      ])
      const speechLines = sp.status === 'fulfilled'
        ? (sp.value.lines || sp.value.entries || []).map(x => ({ id: x.id, speaker: (x as Record<string, unknown>).speaker_name as string || x.speaker, text: x.text, at: x.at }))
        : []
      const talkLines = tt.status === 'fulfilled' ? (tt.value.exchanges || tt.value.messages || []) : []
      talkMessages.value = speechLines.length ? speechLines : talkLines
      if (pl.status === 'fulfilled') privateEntries.value = pl.value.messages || pl.value.private_log || pl.value.entries || []
    } else if (activeTab.value === 'travel') {
      if (!travelSupported.value) {
        travelOptions.value = []
      } else {
        const tr = await gamesApi.travelOptions(props.gameKey).catch(() => ({ options: [] }))
        travelOptions.value = tr.options || (tr as unknown as { destinations?: Array<Record<string, unknown>> }).destinations || []
      }
    } else if (activeTab.value === 'seats') {
      syncAwayStates()
      const bs = await gamesApi.partyBackstoryGet(props.gameKey).catch(() => ({ backstory: '', text: '' }))
      partyBackstory.value = bs.backstory || bs.text || props.game?.table_chronicle?.party_backstory?.text || ''
    } else if (activeTab.value === 'prefs') {
      const prefRes = await gamesApi.preferencesGet(props.gameKey).catch(() => ({ preferences: {} }))
      prefs.value = (prefRes.preferences && typeof prefRes.preferences === 'object' ? { ...prefRes.preferences } : {})
      const ct = await gamesApi.contextTrace(props.gameKey).catch(() => ({ trace: null }))
      contextTrace.value = ct.trace || null
    }
  } catch { /* ignore */ } finally {
    loading.value = false
  }
}

async function runCombatAction(actionId: string) {
  busy.value = true
  try { await gamesApi.combatAction(props.gameKey, { action_id: actionId, action: actionId }); toast.success(t('actAction')); emit('refresh'); await loadTabData() } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}
async function advanceCombat() {
  busy.value = true
  try { await gamesApi.combatAdvance(props.gameKey); emit('refresh'); await loadTabData() } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}
async function doRest(kind: 'short' | 'long') {
  if (!primaryUserId.value) return
  busy.value = true
  try {
    const opts = await gamesApi.restOptions(props.gameKey, primaryUserId.value).catch(() => ({} as Record<string, unknown>))
    await gamesApi.requestRest(props.gameKey, primaryUserId.value, kind, Number(opts.revision ?? opts.expected_revision ?? 0))
    toast.success(kind === 'short' ? t('shortRest') : t('longRest')); emit('refresh'); await loadTabData()
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}
async function sendTableTalk() {
  if (!talkDraft.value.trim()) return
  busy.value = true
  try { await gamesApi.say(props.gameKey, talkDraft.value.trim()); talkDraft.value = ''; await loadTabData() } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}
async function sendPrivateMsg() {
  if (!privateDraft.value.trim()) return
  busy.value = true
  try {
    await gamesApi.privateMessage(props.gameKey, { text: privateDraft.value.trim(), user_id: privateRecipient.value || primaryUserId.value || undefined })
    privateDraft.value = ''; await loadTabData()
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}
async function toggleAway(userId: string) {
  const nextAway = !awayStates.value[userId]; busy.value = true
  try { await gamesApi.setPlayerAway(props.gameKey, userId, nextAway); awayStates.value = { ...awayStates.value, [userId]: nextAway }; emit('refresh') } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}
async function toggleAiControl(p: PlayerSeat) {
  const nextMode = p.control?.mode === 'ai' ? 'human' : 'ai'; busy.value = true
  try { await gamesApi.setPlayerControl(props.gameKey, p.user_id, nextMode); emit('refresh') } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function copySeatLink(userId: string) {
  try {
    const res = await gamesApi.createSeatToken(props.gameKey, userId)
    const token = res.token || res.seat_token || ''
    const url = token
      ? `${window.location.origin}/#/join?game=${encodeURIComponent(props.gameKey)}&seat=${encodeURIComponent(token)}`
      : `${window.location.origin}/#/join?game=${encodeURIComponent(props.gameKey)}`
    if (await copyToClipboard(url)) toast.success(t('copied'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function savePartyBackstory() {
  busy.value = true
  try {
    await gamesApi.partyBackstorySave(props.gameKey, partyBackstory.value)
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function requestTravel(dest: string) {
  busy.value = true
  try {
    await gamesApi.travelRequest(props.gameKey, dest)
    toast.success(dest)
    emit('refresh')
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function savePreferences() {
  busy.value = true
  try {
    await gamesApi.preferencesSave(props.gameKey, prefs.value)
    if (roomPassword.value !== '') {
      await gamesApi.setRoomPassword(props.gameKey, roomPassword.value)
      roomPassword.value = ''
    }
    toast.success(t('settingsSaved'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

watch(() => props.open, (v) => {
  if (!v) return
  if (props.initialTab && activeTab.value !== props.initialTab) {
    activeTab.value = props.initialTab
    return
  }
  void loadTabData()
})
watch(activeTab, () => { if (props.open) void loadTabData() })
</script>

<template>
  <DfModal :open="open" :title="t('tableHubTitle')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-4">
      <div class="grid grid-cols-3 sm:grid-cols-6 gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1">
        <button
          v-for="tab in ([
            { id: 'combat', label: t('tabCombatActions'), icon: Swords },
            { id: 'rest', label: t('tabSpellsRest'), icon: Sparkles },
            { id: 'talk', label: t('tabTableTalk'), icon: MessageSquare },
            { id: 'seats', label: t('tabSeatsAi'), icon: Users },
            { id: 'travel', label: t('tabTravel'), icon: Compass },
            { id: 'prefs', label: t('tabSessionPrefs'), icon: Settings2 },
          ] as const)"
          :key="tab.id"
          type="button"
          class="h-9 px-2.5 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
          :class="activeTab === tab.id
            ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] border border-[var(--accent-border)]/70'
            : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="activeTab = tab.id"
        >
          <component :is="tab.icon" class="h-3.5 w-3.5 shrink-0" />
          <span class="truncate">{{ tab.label }}</span>
        </button>
      </div>

      <!-- TAB 1: Combat -->
      <div v-if="activeTab === 'combat'" class="space-y-4">
        <div v-if="combatState" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3.5 flex items-center justify-between gap-3">
          <div class="text-xs">
            <strong class="text-[var(--accent-strong)]">{{ t('tabCombatActions') }}</strong>
          </div>
          <DfButton size="sm" variant="primary" :loading="busy" @click="advanceCombat">
            {{ t('advanceCombatTurn') }}
          </DfButton>
        </div>

        <div v-if="availableActions.length" class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <button
            v-for="(act, idx) in availableActions"
            :key="act.id || idx"
            type="button"
            :disabled="busy"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 hover:border-[var(--accent-border)] p-3 text-left transition-colors cursor-pointer"
            @click="runCombatAction(String(act.id || act.label || ''))"
          >
            <div class="flex items-center justify-between gap-2">
              <strong class="text-xs font-bold text-[var(--text-primary)]">{{ act.label || act.id }}</strong>
              <span v-if="act.kind" class="text-[10.5px] font-mono text-[var(--accent-strong)]">{{ act.kind }}</span>
            </div>
            <p v-if="act.description" class="text-[11.5px] text-[var(--text-muted)] mt-1 line-clamp-2">{{ act.description }}</p>
          </button>
        </div>
        <p v-else-if="!loading" class="py-8 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
      </div>

      <!-- TAB 2: Spells & Rest -->
      <div v-else-if="activeTab === 'rest'" class="space-y-4">
        <div class="flex flex-wrap items-center gap-2.5">
          <DfButton size="md" variant="outline" :loading="busy" :disabled="!primaryUserId" @click="doRest('short')">
            <Sun class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('shortRest') }}</span>
          </DfButton>
          <DfButton size="md" variant="primary" :loading="busy" :disabled="!primaryUserId" @click="doRest('long')">
            <Moon class="h-4 w-4" />
            <span>{{ t('longRest') }}</span>
          </DfButton>
        </div>
        <div v-if="Object.keys(spellSlots).length" class="flex flex-wrap gap-2">
          <span v-for="(val, lvl) in spellSlots" :key="lvl" class="px-3 py-1.5 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-mono text-[var(--accent-strong)]">
            Lv.{{ lvl }}: {{ typeof val === 'object' ? JSON.stringify(val) : val }}
          </span>
        </div>
        <div v-if="spells.length" class="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-64 overflow-y-auto">
          <div v-for="(sp, i) in spells" :key="i" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 flex items-center gap-2.5">
            <Flame class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
            <div class="min-w-0">
              <strong class="block text-xs font-semibold text-[var(--text-primary)] truncate">{{ sp.name || sp.id }}</strong>
              <span v-if="sp.level !== undefined" class="text-[11px] text-[var(--text-muted)]">Lv.{{ sp.level }}</span>
            </div>
          </div>
        </div>
        <p v-else-if="!loading" class="py-6 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
      </div>

      <!-- TAB 3: Table Talk & Private Messages (with recipient selector!) -->
      <div v-else-if="activeTab === 'talk'" class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div class="space-y-2.5">
          <h4 class="text-xs font-bold text-[var(--accent-strong)]">{{ t('tabTableTalk') }}</h4>
          <div class="h-48 overflow-y-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2">
            <p v-if="!talkMessages.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
            <div v-for="(m, i) in talkMessages" :key="m.id || i" class="text-xs">
              <strong class="text-[var(--accent-strong)]">{{ m.speaker || t('player') }}: </strong>
              <span class="text-[var(--text-primary)]">{{ m.text }}</span>
            </div>
          </div>
          <div class="flex gap-2">
            <DfInput v-model="talkDraft" :placeholder="t('sendTalkPlaceholder')" @keydown.enter.prevent="sendTableTalk" />
            <DfButton size="md" variant="primary" :loading="busy" :disabled="!talkDraft.trim()" @click="sendTableTalk">
              <Send class="h-4 w-4" />
            </DfButton>
          </div>
        </div>

        <div class="space-y-2.5">
          <div class="flex items-center justify-between gap-2">
            <h4 class="text-xs font-bold text-[var(--info)]">{{ t('privateNotesTitle') }}</h4>
            <select
              v-if="players.length"
              v-model="privateRecipient"
              class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-[11px] text-[var(--text-primary)] outline-none"
            >
              <option v-for="p in players" :key="p.user_id" :value="p.user_id">{{ p.character_name }}</option>
            </select>
          </div>
          <div class="h-48 overflow-y-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2">
            <p v-if="!privateEntries.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
            <div v-for="(m, i) in privateEntries" :key="m.id || i" class="text-xs">
              <strong class="text-[var(--info)]">{{ m.character_name || m.speaker || gmTitle }}: </strong>
              <span class="text-[var(--text-primary)]">{{ m.text }}</span>
            </div>
          </div>
          <div class="flex gap-2">
            <DfInput v-model="privateDraft" :placeholder="t('privateNotesTitle')" @keydown.enter.prevent="sendPrivateMsg" />
            <DfButton size="md" variant="outline" :loading="busy" :disabled="!privateDraft.trim()" @click="sendPrivateMsg">
              <Send class="h-4 w-4" />
            </DfButton>
          </div>
        </div>
      </div>

      <!-- TAB 4: Seats, Bidirectional Away/AI Toggle & Party Backstory -->
      <div v-else-if="activeTab === 'seats'" class="space-y-4">
        <div class="space-y-2">
          <div
            v-for="p in players"
            :key="p.user_id"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 p-3 flex flex-wrap items-center justify-between gap-2"
          >
            <div class="min-w-0">
              <strong class="block text-sm font-semibold text-[var(--text-primary)] truncate">{{ p.character_name }}</strong>
              <span class="text-[11px] font-mono text-[var(--text-muted)]">{{ p.user_id }} · {{ p.control?.mode || 'human' }}</span>
            </div>
            <div class="flex items-center gap-1.5">
              <DfButton size="xs" variant="outline" @click="copySeatLink(p.user_id)">
                <Copy class="h-3.5 w-3.5" />
                <span>{{ t('copyInviteLink') }}</span>
              </DfButton>
              <DfButton size="xs" :variant="p.control?.mode === 'ai' ? 'accent-soft' : 'outline'" :loading="busy" @click="toggleAiControl(p)">
                <Bot class="h-3.5 w-3.5" />
                <span>{{ p.control?.mode === 'ai' ? t('aiSeat') : t('humanSeat') }}</span>
              </DfButton>
              <DfButton size="xs" :variant="awayStates[p.user_id] ? 'primary' : 'outline'" :loading="busy" @click="toggleAway(p.user_id)">
                <span>{{ awayStates[p.user_id] ? t('resume') : t('seatAway') }}</span>
              </DfButton>
            </div>
          </div>
        </div>
        <div class="space-y-2 pt-3 border-t border-[var(--border-subtle)]">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('partyBackstoryTitle') }}</label>
          <textarea v-model="partyBackstory" rows="3" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs text-[var(--text-primary)] outline-none" />
          <div class="flex justify-end">
            <DfButton size="xs" variant="primary" :loading="busy" @click="savePartyBackstory">{{ t('saveAction') }}</DfButton>
          </div>
        </div>
      </div>

      <!-- TAB 5: Travel Options -->
      <div v-else-if="activeTab === 'travel'" class="space-y-3">
        <div v-if="travelOptions.length" class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <button
            v-for="(opt, i) in travelOptions"
            :key="i"
            type="button"
            :disabled="busy"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/80 hover:border-[var(--accent-border)] p-3.5 text-left cursor-pointer"
            @click="requestTravel(String(opt.ref || opt.id || opt.name || opt.destination || ''))"
          >
            <strong class="block text-sm font-semibold text-[var(--text-primary)]">{{ opt.name || opt.ref || opt.destination || opt.id }}</strong>
            <p v-if="opt.description || opt.miles" class="text-xs text-[var(--text-muted)] mt-1 line-clamp-2">
              {{ opt.description || (opt.miles ? `${opt.miles}` : '') }}
            </p>
          </button>
        </div>
        <p v-else-if="!loading" class="py-8 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
      </div>

      <!-- TAB 6: Exact-Contract Session Preferences, GM Command Line & Rendered Context Trace -->
      <div v-else class="space-y-4">
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div class="space-y-1">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('narrativePerspectiveLabel') }}</label>
            <select v-model="prefs.narrative_perspective" class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none">
              <option value="auto">{{ t('perspectiveAuto') }}</option>
              <option value="immersive">{{ t('perspectiveImmersive') }}</option>
              <option value="third_person">{{ t('perspectiveThird') }}</option>
            </select>
          </div>
          <div class="space-y-1">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('diceRevealMode') }}</label>
            <select v-model="prefs.dice_reveal_mode" class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none">
              <option value="auto">{{ t('diceRevealAuto') }}</option>
              <option value="click">{{ t('diceRevealClick') }}</option>
            </select>
          </div>
          <div class="space-y-1">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('storyModeLabel') }}</label>
            <select v-model="prefs.story_mode" class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none">
              <option value="prose">{{ t('storyModeProse') }}</option>
              <option value="dialogue">{{ t('storyModeDialogue') }}</option>
            </select>
          </div>
          <div class="sm:col-span-3 space-y-1">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('roomPasswordLabel') }}</label>
            <DfInput v-model="roomPassword" type="password" placeholder="••••••" />
          </div>
        </div>
        <div class="flex justify-end">
          <DfButton size="md" variant="primary" :loading="busy" @click="savePreferences">{{ t('saveAction') }}</DfButton>
        </div>

        <!-- GM Console Command Line -->
        <div class="pt-3 border-t border-[var(--border-subtle)] space-y-2">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('gmWorkbench') }}</label>
          <div class="flex gap-2">
            <DfInput v-model="gmCmdInput" :placeholder="t('gmCommandPlaceholder')" @keydown.enter.prevent="runGmCommand" />
            <DfButton size="md" variant="outline" :loading="busy" :disabled="!gmCmdInput.trim()" @click="runGmCommand">{{ t('gmCommandRun') }}</DfButton>
          </div>
        </div>

        <!-- Rendered Context Trace Summary -->
        <div v-if="contextTrace" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3.5 space-y-2 text-xs">
          <div class="flex items-center justify-between font-semibold text-[var(--accent-strong)]">
            <span>{{ t('contextTraceTitle') }}</span>
            <span class="font-mono">{{ contextTrace.prompt_tokens || 0 }} / {{ contextTrace.limit_tokens || 0 }} tokens</span>
          </div>
          <div v-if="Array.isArray(contextTrace.sections)" class="flex flex-wrap gap-1.5">
            <span
              v-for="(sec, idx) in (contextTrace.sections as Array<Record<string, unknown>>)"
              :key="idx"
              class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-secondary)]"
            >
              {{ sec.id }}: {{ sec.tokens }}t
            </span>
          </div>
        </div>
      </div>
    </div>
  </DfModal>
</template>

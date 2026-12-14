<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ArrowRight, KeyRound, ShieldCheck, UserPlus, Users } from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage, getSeatToken, setCurrentGameKey, storeRoomToken, storeSeatToken } from '@/api/client'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useThemeState } from '@/lib/theme'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { locale, t, options: localeOptions } = useAppLocale()
const showEyebrow = computed(() => locale.value === 'zh-CN' || locale.value === 'ja')
const { previews } = useThemeState()
const toast = useToastStore()

const gameKey = ref(String(route.query.game || ''))
const seatToken = ref(String(route.query.seat || route.query.token || ''))
const roomPassword = ref('')
const characterName = ref('')
const race = ref('')
const charClass = ref('')
const background = ref('')
const game = ref<GameDetail | null>(null)
const party = ref<PlayerSeat[]>([])
const loading = ref(false)
const joining = ref(false)
const errMsg = ref('')

const canJoin = computed(() => Boolean(gameKey.value.trim()) && (Boolean(seatToken.value.trim()) || Boolean(characterName.value.trim())))

async function loadRoom() {
  const key = gameKey.value.trim()
  if (!key) return
  loading.value = true
  errMsg.value = ''
  try {
    const [d, chars] = await Promise.all([
      gamesApi.detail(key),
      gamesApi.characters(key).catch(() => ({ players: [] })),
    ])
    game.value = d
    party.value = chars.players || []
  } catch (err) {
    errMsg.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

async function joinTable() {
  const key = gameKey.value.trim()
  if (!key) return
  joining.value = true
  errMsg.value = ''
  try {
    if (roomPassword.value.trim()) {
      const pw = await gamesApi.verifyRoomPassword(key, roomPassword.value.trim())
      if (pw.room_token) storeRoomToken(key, pw.room_token)
    }
    let userId = ''
    const effectiveSeat = seatToken.value.trim() || getSeatToken(key)
    if (effectiveSeat) {
      storeSeatToken(key, effectiveSeat)
      const res = await gamesApi.claimSeatToken(key, effectiveSeat)
      userId = String(res.user_id || '')
      if (res.seat_token) storeSeatToken(key, res.seat_token)
    } else {
      const res = await gamesApi.joinAsPlayer(key, {
        character_name: characterName.value.trim(),
        race: race.value.trim() || undefined,
        class: charClass.value.trim() || undefined,
        background: background.value.trim() || undefined,
      })
      userId = String(res.user_id || '')
      if (res.seat_token) storeSeatToken(key, res.seat_token)
    }
    setCurrentGameKey(key)
    toast.success(t('enterGame'))
    void router.push({ name: 'play', query: { game: key, ...(userId ? { user: userId } : {}) } })
  } catch (err) {
    errMsg.value = errorMessage(err)
  } finally {
    joining.value = false
  }
}

onMounted(() => {
  // Scrub sensitive ?seat= / ?token= from URL immediately after storing in localStorage
  const key = gameKey.value.trim()
  const rawSeat = String(route.query.seat || route.query.token || '')
  if (key && rawSeat) {
    storeSeatToken(key, rawSeat)
    void router.replace({ name: 'join', query: { game: key } })
  }
  if (key) void loadRoom()
})
</script>

<template>
  <div class="relative min-h-screen w-full flex flex-col overflow-hidden bg-[#080b13]">
    <div class="pointer-events-none absolute inset-0 bg-cover bg-center scale-[1.03]" :style="{ backgroundImage: `url('${previews.login}')` }" />
    <div class="pointer-events-none absolute inset-0" style="background: linear-gradient(180deg, rgba(8,11,19,0.58) 0%, rgba(8,11,19,0.92) 100%);" />

    <!-- Top Join HUD Bar -->
    <header class="relative z-10 h-14 px-5 border-b border-white/10 bg-black/35 backdrop-blur-md flex items-center justify-between gap-3">
      <div class="flex items-center gap-3 min-w-0">
        <BrandLogo :size="28" />
        <span v-if="game?.world_name" class="text-xs text-slate-300 truncate hidden sm:inline">· {{ game.world_name }}</span>
      </div>
      <div class="flex items-center gap-2">
        <select v-model="locale" class="h-8 rounded-lg border border-white/15 bg-black/45 px-2.5 py-0 leading-8 text-xs text-slate-200 outline-none">
          <option v-for="opt in localeOptions" :key="opt.value" :value="opt.value" class="bg-[#0e131f] text-slate-100">{{ opt.short }}</option>
        </select>
        <DfButton size="xs" variant="outline" class="bg-black/45 text-slate-200 border-white/15" @click="router.push('/overview')">
          <ArrowLeft class="h-3.5 w-3.5" />
          <span>{{ t('backToOverview') }}</span>
        </DfButton>
      </div>
    </header>

    <div class="relative z-10 flex-1 flex items-center justify-center p-4 sm:p-8">
      <div class="w-full max-w-[920px] grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_320px] gap-6 items-start">
        <!-- Main Join Form -->
        <div class="df-hero-frame df-liquid-glass rounded-3xl p-7 space-y-5">
          <div class="space-y-1.5">
            <p v-if="showEyebrow" class="df-eyebrow">MULTIPLAYER TABLE</p>
            <h1 class="df-display text-2xl font-bold text-[var(--text-primary)]">{{ game?.world_name || t('joinTableTitle') }}</h1>
            <p class="text-xs text-[var(--text-muted)]">{{ game?.scene || t('joinTableSubtitle') }}</p>
          </div>

          <div class="space-y-3.5">
            <div class="space-y-1">
              <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('gameKeyLabel') }}</label>
              <div class="flex gap-2">
                <DfInput v-model="gameKey" :placeholder="t('gameKeyLabel')" />
                <DfButton size="md" variant="outline" :loading="loading" @click="loadRoom">{{ t('refresh') }}</DfButton>
              </div>
            </div>

            <div class="space-y-1">
              <label class="text-xs font-medium text-[var(--text-secondary)] inline-flex items-center gap-1.5">
                <UserPlus class="h-3.5 w-3.5" />{{ t('characterName') }}
              </label>
              <DfInput v-model="characterName" :placeholder="t('characterNamePlaceholder')" />
            </div>

            <div class="grid grid-cols-2 gap-3">
              <div class="space-y-1">
                <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('originIdentity') }}</label>
                <DfInput v-model="race" />
              </div>
              <div class="space-y-1">
                <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('classRole') }}</label>
                <DfInput v-model="charClass" />
              </div>
            </div>

            <div class="space-y-1">
              <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('background') }} ({{ t('optional') }})</label>
              <textarea v-model="background" rows="3" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 text-xs text-[var(--text-primary)] outline-none" />
            </div>

            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div class="space-y-1">
                <label class="text-xs font-medium text-[var(--text-secondary)] inline-flex items-center gap-1.5">
                  <KeyRound class="h-3.5 w-3.5" />{{ t('seatTokenLabel') }} ({{ t('optional') }})
                </label>
                <DfInput v-model="seatToken" :placeholder="t('seatTokenLabel')" />
              </div>
              <div class="space-y-1">
                <label class="text-xs font-medium text-[var(--text-secondary)] inline-flex items-center gap-1.5">
                  <ShieldCheck class="h-3.5 w-3.5" />{{ t('enterPassword') }} ({{ t('optional') }})
                </label>
                <DfInput v-model="roomPassword" type="password" placeholder="••••••" />
              </div>
            </div>

            <p v-if="errMsg" class="rounded-lg bg-[var(--danger-soft)] border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] px-3 py-2 text-xs text-[var(--danger)]">
              {{ errMsg }}
            </p>

            <DfButton variant="primary" size="lg" class="w-full" :loading="joining" :disabled="!canJoin" @click="joinTable">
              <span>{{ t('enterGame') }}</span>
              <ArrowRight class="h-4 w-4" />
            </DfButton>
          </div>
        </div>

        <!-- Right Party Roster Preview Sidebar -->
        <aside class="df-liquid-glass rounded-3xl p-5 space-y-3.5">
          <div class="flex items-center justify-between gap-2 pb-2.5 border-b border-[var(--border-subtle)]">
            <span class="text-xs font-bold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
              <Users class="h-4 w-4" />
              {{ t('partyPreviewTitle') }}
            </span>
            <span class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[11px] font-mono text-[var(--accent-strong)]">
              {{ party.length }}
            </span>
          </div>
          <p v-if="game?.rule_name || game?.rule_id" class="text-[11px] font-mono text-[var(--text-muted)]">
            {{ game.rule_name || game.rule_id }}
          </p>
          <p v-if="!party.length" class="py-6 text-center text-xs text-[var(--text-muted)]">{{ t('noCharacters') }}</p>
          <div v-else class="space-y-2.5 max-h-[420px] overflow-y-auto">
            <article v-for="p in party" :key="p.user_id" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/80 p-3 space-y-1">
              <div class="flex items-center justify-between gap-2">
                <strong class="text-xs font-bold text-[var(--text-primary)] truncate">{{ p.character_name }}</strong>
                <span class="text-[10.5px] px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold">Lv.{{ p.character_sheet?.level || 1 }}</span>
              </div>
              <p class="text-[11px] text-[var(--text-muted)] truncate">
                {{ [p.character_sheet?.race, p.character_sheet?.class].filter(Boolean).join(' · ') }}
                <span v-if="p.control?.mode"> · {{ p.control.mode }}</span>
              </p>
              <p v-if="p.character_sheet?.max_hp" class="text-[11px] font-mono text-[var(--text-secondary)]">
                HP {{ p.character_sheet.hp }} / {{ p.character_sheet.max_hp }}
              </p>
            </article>
          </div>
        </aside>
      </div>
    </div>
  </div>
</template>

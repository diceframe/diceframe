<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowLeft, Bot, Clock, Play, RefreshCw, Share2, Shield, User } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { rulesetsApi, type ProfileView } from './api'

const props = defineProps<{
  gameKey: string
  initial: ProfileView
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const state = ref<ProfileView>(props.initial)
const busy = ref(false)
const err = ref('')

const hasSection = (section: string) => Boolean(state.value.profile?.ui_sections?.includes(section))
const selectedActor = computed(() => state.value.actors.find(a => a.uid === state.value.actor_uid))
const actorOptions = computed(() => state.value.actors.map(a => ({ value: a.uid, label: a.name })))

function actorName(uid: string): string {
  return state.value.actors.find(a => a.uid === uid)?.name || uid || '—'
}

async function reload(actorUid = state.value.actor_uid) {
  if (busy.value) return
  busy.value = true
  err.value = ''
  try {
    state.value = await rulesetsApi.profileView(props.gameKey, actorUid)
  } catch (e) {
    err.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}

async function act(type: 'advance' | 'move' | 'auto', moveId?: string) {
  if (busy.value) return
  busy.value = true
  err.value = ''
  try {
    const body: Record<string, unknown> = {
      type,
      expected_revision: state.value.revision,
      expected_run_id: state.value.run_id,
    }
    if (type !== 'advance') {
      body.actor_uid = state.value.actor_uid
      body.expected_control_revision = state.value.control_revision
      if (moveId) body.move_id = moveId
    }
    const res = await rulesetsApi.profileAction(props.gameKey, body)
    if (res.view) state.value = res.view
  } catch (e) {
    err.value = errorMessage(e)
    toast.error(err.value)
  } finally {
    busy.value = false
  }
}

async function toggleControl() {
  if (busy.value) return
  busy.value = true
  err.value = ''
  try {
    const nextMode = state.value.control_mode === 'ai' ? 'human' : 'ai'
    await gamesApi.setPlayerControl(props.gameKey, state.value.actor_uid, nextMode)
    await reload()
  } catch (e) {
    err.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="h-full overflow-y-auto px-4 md:px-8 py-6">
    <div class="mx-auto max-w-5xl space-y-5">
      <!-- Header -->
      <header class="rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface-1)]/90 px-5 py-4 flex flex-wrap items-center justify-between gap-3">
        <div class="min-w-0 space-y-1">
          <div class="flex items-center gap-2 text-xs text-[var(--text-muted)]">
            <router-link v-if="state.is_gm" to="/overview" class="inline-flex items-center gap-1 hover:text-[var(--accent-strong)]">
              <ArrowLeft class="h-3.5 w-3.5" />
              <span>{{ t('overview') }}</span>
            </router-link>
            <span class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium">{{ state.status }}</span>
            <span v-if="state.weather" class="font-mono">{{ state.weather }}</span>
          </div>
          <h1 class="df-display text-xl font-bold text-[var(--text-primary)] truncate">{{ state.game_name }}</h1>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <div class="inline-flex items-center gap-2 px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-mono">
            <Clock class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span v-if="state.progression.mode === 'phase'">{{ state.progression.phase }} · #{{ state.progression.cycle }}</span>
            <span v-else>Day {{ state.progression.day }}</span>
          </div>
          <DfButton v-if="state.can_advance" size="sm" variant="primary" :loading="busy" @click="act('advance')">
            <Play class="h-3.5 w-3.5" />
            <span>{{ t('profileAdvance') }}</span>
          </DfButton>
          <DfButton size="sm" variant="outline" :loading="busy" :title="t('refresh')" :aria-label="t('refresh')" @click="reload()">
            <RefreshCw class="h-3.5 w-3.5" />
          </DfButton>
        </div>
      </header>

      <p v-if="err" class="rounded-xl border border-[var(--danger)]/40 bg-[var(--danger)]/10 px-4 py-2.5 text-xs text-[var(--danger)]">
        {{ err }}
      </p>

      <!-- Resources & Clocks -->
      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <section v-if="hasSection('resources')" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
          <h2 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('profileResources') }}</h2>
          <div class="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
            <div v-for="(val, k) in state.resources" :key="k" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2.5">
              <div class="text-[11px] text-[var(--text-muted)] truncate">{{ k }}</div>
              <div class="df-display text-lg font-bold text-[var(--accent-strong)] font-mono">{{ val }}</div>
            </div>
          </div>
        </section>

        <section v-if="hasSection('clocks')" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
          <h2 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('profileClocks') }}</h2>
          <div class="space-y-2.5">
            <div v-for="(val, k) in state.clocks" :key="k" class="space-y-1">
              <div class="flex items-center justify-between text-xs">
                <span class="text-[var(--text-primary)]">{{ k }}</span>
                <span class="font-mono text-[var(--accent-strong)]">
                  {{ typeof val === 'object' && val !== null ? `${(val as Record<string, unknown>).value ?? (val as Record<string, unknown>).current ?? 0} / ${(val as Record<string, unknown>).max ?? 4}` : val }}
                </span>
              </div>
              <div class="h-2 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
                <div
                  class="h-full bg-[var(--accent)] rounded-full transition-all"
                  :style="{
                    width: `${Math.min(100, ((typeof val === 'object' && val !== null ? Number((val as Record<string, unknown>).value ?? (val as Record<string, unknown>).current ?? 0) : Number(val)) / (typeof val === 'object' && val !== null ? Number((val as Record<string, unknown>).max || 4) : 4)) * 100)}%`,
                  }"
                />
              </div>
            </div>
          </div>
        </section>
      </div>

      <!-- Actions Bar -->
      <section class="rounded-2xl border border-[var(--accent-border)]/50 bg-[var(--bg-surface-1)] p-4 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-2.5">
            <h2 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('profileActions') }}</h2>
            <div v-if="state.is_gm" class="w-44">
              <DfSelect
                :model-value="state.actor_uid"
                :options="actorOptions"
                @update:model-value="(v) => reload(String(v))"
              />
            </div>
            <span v-else class="text-xs font-semibold text-[var(--text-primary)]">{{ selectedActor?.name }}</span>
          </div>
          <DfButton v-if="state.is_gm" size="xs" variant="outline" :loading="busy" @click="toggleControl">
            <Bot v-if="state.control_mode !== 'ai'" class="h-3.5 w-3.5" />
            <User v-else class="h-3.5 w-3.5" />
            <span>{{ state.control_mode === 'ai' ? t('profileRestore') : t('profileTakeover') }}</span>
          </DfButton>
        </div>

        <div class="flex flex-wrap gap-2">
          <template v-if="state.control_mode === 'human'">
            <DfButton
              v-for="action in state.actions"
              :key="action.id"
              size="sm"
              variant="outline"
              :loading="busy"
              @click="act('move', action.id)"
            >
              {{ action.label || action.id }}
            </DfButton>
          </template>
          <DfButton
            v-if="state.is_gm && state.control_mode === 'ai' && state.actions.length"
            size="sm"
            variant="primary"
            :loading="busy"
            @click="act('auto')"
          >
            {{ t('profileAutoMove') }}
          </DfButton>
        </div>
        <p v-if="!state.actions.length && state.status === 'active'" class="text-xs text-[var(--text-muted)]">
          {{ t('profileWaiting') }}
        </p>
      </section>

      <!-- Actors -->
      <section v-if="hasSection('actors')" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
        <h2 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('profileActors') }}</h2>
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          <article v-for="actor in state.actors" :key="actor.uid" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3.5 space-y-2 text-xs">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-sm text-[var(--text-primary)] truncate">{{ actor.name }}</strong>
              <router-link
                v-if="state.is_gm && actor.uid !== state.gm_uid"
                :to="{ name: 'play', query: { game: gameKey, user: actor.uid, share: '1' } }"
                class="inline-flex items-center gap-1 text-[11px] text-[var(--accent-strong)] hover:underline"
              >
                <Share2 class="h-3 w-3" />
              </router-link>
            </div>
            <div v-if="actor.health !== undefined" class="flex items-center gap-1.5 font-mono text-[var(--text-secondary)]">
              <Shield class="h-3.5 w-3.5 text-[var(--success)]" />
              <span>HP {{ actor.health }}{{ (actor as Record<string, unknown>).max_health ? ` / ${(actor as Record<string, unknown>).max_health}` : '' }}</span>
            </div>
            <div v-if="actor.stress !== undefined" class="font-mono text-[var(--text-secondary)]">
              Stress {{ actor.stress }} · Harm {{ actor.harm ?? 0 }}
            </div>
            <div v-if="actor.stats && Object.keys(actor.stats).length" class="flex flex-wrap gap-1.5">
              <span v-for="(v, k) in actor.stats" :key="k" class="px-2 py-0.5 rounded bg-[var(--bg-surface-3)] font-mono text-[11px]">
                {{ k }}: {{ v }}
              </span>
            </div>
            <p class="text-[11px] text-[var(--text-muted)] truncate">{{ actor.inventory?.join(' · ') || '—' }}</p>
          </article>
        </div>
      </section>

      <!-- History -->
      <section v-if="hasSection('history')" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2.5">
        <h2 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('profileHistory') }}</h2>
        <ol class="space-y-1.5 text-xs text-[var(--text-secondary)] font-mono">
          <li v-for="ev in [...state.history].reverse()" :key="ev.revision" class="px-3 py-1.5 rounded-lg bg-[var(--bg-surface-2)]/70">
            #{{ ev.revision }} · {{ actorName(ev.actor_uid) }} · {{ ev.move_id || t('profileAdvance') }}
            <span v-if="ev.roll !== undefined"> · d6={{ ev.roll }}</span>
            <span v-if="ev.success !== undefined"> · {{ ev.success ? 'OK' : 'FAIL' }}</span>
            <span v-if="ev.weather"> · {{ ev.weather }}</span>
          </li>
        </ol>
      </section>
    </div>
  </div>
</template>

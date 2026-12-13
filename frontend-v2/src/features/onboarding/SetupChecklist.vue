<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { RouterLink } from 'vue-router'
import { NIcon } from 'naive-ui'
import { ArrowForwardOutline, CheckmarkCircleOutline } from '@vicons/ionicons5'
import type { AppConfig } from '@/api/types'
import { useLocale } from '@/composables/useLocale'
import { isLlmConfigReady } from '@/utils/modelConfiguration'
import SetupWizardModal from './SetupWizardModal.vue'
import { setupChecklistCopy } from './setupChecklistCopy'
import { setupWizardCopy } from './setupWizardCopy'

const props = withDefaults(defineProps<{
  /** Live configuration; the parent owns loading and retries. */
  config?: Partial<AppConfig> | null
  /** Backend/projection error, shown instead of steps so retry stays reachable. */
  error?: string
  /** The configuration is still unknown (first read or a retry), so nothing can be counted yet. */
  loading?: boolean
  /** The archive already has a save; step 3 is then done. */
  hasGames?: boolean
  /** `models` drops the first-game step; use it on the settings page. */
  scope?: 'full' | 'models'
  /** The checklist teaches configuration; hide it once the main model is usable. */
  hideWhenReady?: boolean
  compact?: boolean
}>(), {
  config: null,
  error: '',
  loading: false,
  hasGames: false,
  scope: 'full',
  hideWhenReady: false,
  compact: false,
})

// `join` asks the parent to open its "join a friend" entry; only offered in the full scope.
const emit = defineEmits<{ retry: []; join: [] }>()

type SetupState = 'done' | 'current' | 'todo'

const { locale, t } = useLocale()
const copy = computed(() => setupChecklistCopy(locale.value))
const wizardCopy = computed(() => setupWizardCopy(locale.value))
const wizardOpen = ref(false)
const titleId = `setup-title-${useId()}`
const stepsId = `setup-steps-${useId()}`

// Collapsed state is a per-browser preference, remembered only while the setup
// is still incomplete; a configured install never sees the checklist at all.
const choiceKey = 'diceframe:onboarding:setup:v1'

function readChoice(): 'open' | 'closed' | null {
  try {
    const stored = localStorage.getItem(choiceKey)
    return stored === 'closed' || stored === 'open' ? stored : null
  } catch {
    return null
  }
}

const choice = ref<'open' | 'closed' | null>(readChoice())

const steps = computed<Array<{ id: 'provider' | 'model' | 'game'; title: string; hint: string; action: string; to: Record<string, unknown>; state: SetupState }>>(() => {
  const providerDone = (props.config?.ai_providers || []).length > 0
  const modelDone = isLlmConfigReady(props.config || {})
  const definitions = [
    { id: 'provider' as const, done: providerDone, ...copy.value.steps.provider, to: { name: 'settings', query: { section: 'api' } } },
    { id: 'model' as const, done: modelDone, ...copy.value.steps.model, to: { name: 'settings', query: { section: 'models' } } },
    ...(props.scope === 'full'
      ? [{ id: 'game' as const, done: props.hasGames, ...copy.value.steps.game, to: { name: 'create' } }]
      : []),
  ]
  let previousDone = true
  return definitions.map(definition => {
    const state: SetupState = definition.done ? 'done' : previousDone ? 'current' : 'todo'
    previousDone = previousDone && definition.done
    return { id: definition.id, title: definition.title, hint: definition.hint, action: definition.action, to: definition.to, state }
  })
})

const doneCount = computed(() => steps.value.filter(step => step.state === 'done').length)
const modelReady = computed(() => steps.value.some(step => step.id === 'model')
  && steps.value.filter(step => step.id === 'provider' || step.id === 'model').every(step => step.state === 'done'))
const open = computed(() => (choice.value ? choice.value === 'open' : true))
const progressText = computed(() => copy.value.progress
  .replace('{done}', String(doneCount.value))
  .replace('{total}', String(steps.value.length)))
const progressPercent = computed(() => Math.round((doneCount.value / steps.value.length) * 100))
// An unread configuration would count as "0 done": wait for it instead of showing a wrong total.
const visible = computed(() => (props.error ? true : !props.loading && !(props.hideWhenReady && modelReady.value)))

function toggle(): void {
  choice.value = open.value ? 'closed' : 'open'
  try {
    localStorage.setItem(choiceKey, choice.value)
  } catch {
    // Storage can be blocked; the toggle still works for this visit.
  }
}
</script>

<template>
  <section
    v-if="visible"
    class="setup-checklist"
    :class="{ 'is-compact': compact, 'is-collapsed': !open }"
    :aria-labelledby="titleId"
    data-testid="setup-checklist"
  >
    <header class="setup-head">
      <div class="setup-head-copy">
        <span class="setup-kicker">{{ copy.kicker }}</span>
        <h2 :id="titleId">{{ copy.title }}</h2>
        <p>{{ copy.subtitle }}</p>
      </div>
      <div v-if="!error" class="setup-meter">
        <button
          v-if="!modelReady"
          type="button"
          class="setup-wizard-launch"
          data-df-ui="button"
          data-testid="setup-wizard-open"
          @click="wizardOpen = true"
        >
          {{ wizardCopy.launch }}
        </button>
        <span class="setup-progress-text">{{ progressText }}</span>
        <span class="setup-bar" aria-hidden="true"><i :style="{ width: `${progressPercent}%` }" /></span>
        <button
          type="button"
          class="setup-toggle"
          data-df-ui="button"
          :aria-expanded="open"
          :aria-controls="stepsId"
          data-testid="setup-toggle"
          @click="toggle"
        >
          {{ open ? copy.collapse : copy.expand }}
        </button>
      </div>
    </header>

    <div v-if="error" class="setup-error" role="alert">
      <span>{{ copy.loadError }}<template v-if="error"> · {{ error }}</template></span>
      <button type="button" data-df-ui="button" data-testid="setup-retry" @click="emit('retry')">{{ copy.retry }}</button>
    </div>

    <template v-else>
      <ol v-show="open" :id="stepsId" class="setup-steps">
        <li
          v-for="(step, index) in steps"
          :key="step.id"
          class="setup-step"
          :class="`is-${step.state}`"
          :data-testid="`setup-step-${step.id}`"
        >
          <span class="setup-mark" aria-hidden="true">
            <NIcon v-if="step.state === 'done'" :component="CheckmarkCircleOutline" />
            <template v-else>{{ index + 1 }}</template>
          </span>
          <div class="setup-copy">
            <div class="setup-copy-head">
              <strong>{{ step.title }}</strong>
              <span class="setup-state">{{ copy.states[step.state] }}</span>
            </div>
            <p>{{ step.hint }}</p>
          </div>
          <RouterLink
            v-if="step.state !== 'done'"
            class="setup-action"
            :to="step.to"
            :data-testid="`setup-action-${step.id}`"
          >
            {{ step.action }}
            <NIcon :component="ArrowForwardOutline" aria-hidden="true" />
          </RouterLink>
        </li>
      </ol>

      <!-- An invited player needs none of the steps above; say so instead of
           letting them start configuring a model they will never use. -->
      <p v-if="scope === 'full' && !hasGames" v-show="open" class="setup-guest" data-testid="setup-guest">
        {{ copy.guest }}
        <button type="button" data-df-ui="button" data-testid="setup-join" @click="emit('join')">{{ t('friendJoinTitle') }}</button>
      </p>
    </template>

    <SetupWizardModal
      v-if="wizardOpen"
      @close="wizardOpen = false"
      @completed="emit('retry')"
    />
  </section>
</template>

<style scoped>
.setup-checklist {
  display: grid;
  gap: 10px;
  margin: 0 0 18px;
  padding: 18px 20px 16px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 32%, var(--df-border-soft));
  border-radius: var(--df-radius-lg);
  background: linear-gradient(135deg, color-mix(in srgb, var(--df-accent) 7%, var(--df-surface-1)), var(--df-surface-1));
  box-shadow: var(--df-shadow);
}
.setup-checklist.is-compact { padding: 12px 14px 10px; margin-bottom: 14px; }
.setup-head { display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 10px 20px; }
.setup-head-copy { min-width: 0; }
.setup-kicker { color: var(--df-accent-strong); font-size: 10px; font-weight: 700; letter-spacing: .14em; text-transform: uppercase; }
.setup-head h2 { margin: 4px 0 0; color: var(--df-text); font: 700 clamp(18px, 1.8vw, 22px)/1.3 var(--df-font-title); }
.setup-head p { margin: 4px 0 0; color: var(--df-text-muted); font-size: 13px; line-height: 1.5; }
.setup-meter { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.setup-progress-text { color: var(--df-text-secondary); font-size: 12px; font-variant-numeric: tabular-nums; }
.setup-bar { display: block; width: 92px; height: 5px; overflow: hidden; border-radius: 999px; background: color-mix(in srgb, var(--df-accent) 16%, var(--df-surface-2)); }
.setup-bar i { display: block; height: 100%; border-radius: inherit; background: var(--df-accent); transition: width 200ms ease; }
.setup-toggle {
  min-height: 30px;
  padding: 0 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-sm);
  color: var(--df-text-secondary);
  background: var(--df-surface-2);
  font-size: 12px;
  cursor: pointer;
}
.setup-wizard-launch {
  min-height: 30px;
  padding: 0 12px;
  border-radius: var(--df-radius-sm);
  border: 1px solid color-mix(in srgb, var(--df-accent-strong) 78%, #fff);
  background: linear-gradient(180deg, #e7c47a 0%, #c79a48 56%, #a67a2d 100%);
  color: #191206;
  font-family: var(--df-font-title);
  font-size: 12px;
  font-weight: 800;
  cursor: pointer;
  box-shadow: inset 0 1px 0 rgba(255, 248, 224, 0.45), 0 3px 10px rgba(199, 154, 72, 0.22);
}
.setup-wizard-launch:hover { filter: brightness(1.06); }
.setup-toggle:hover { border-color: var(--df-interactive); color: var(--df-text); }
.setup-steps { display: grid; gap: 8px; margin: 0; padding: 0; list-style: none; }
.setup-step {
  display: grid;
  grid-template-columns: 26px minmax(0, 1fr) auto;
  align-items: start;
  gap: 10px 12px;
  padding: 10px 12px;
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-md);
  background: color-mix(in srgb, var(--df-surface-2) 70%, transparent);
}
.setup-step.is-current { border-color: color-mix(in srgb, var(--df-accent) 58%, var(--df-border-soft)); background: color-mix(in srgb, var(--df-accent) 6%, var(--df-surface-2)); }
.setup-step.is-done { opacity: .82; }
.setup-mark {
  display: grid;
  width: 24px;
  height: 24px;
  place-items: center;
  border: 1px solid var(--df-border-soft);
  border-radius: 50%;
  color: var(--df-text-muted);
  font: 650 12px/1 var(--df-font-body);
}
.setup-step.is-current .setup-mark { border-color: var(--df-accent); color: var(--df-accent-strong); }
.setup-step.is-done .setup-mark { border-color: color-mix(in srgb, var(--df-success, var(--df-accent)) 62%, var(--df-border-soft)); color: var(--df-success, var(--df-accent-strong)); }
.setup-copy { display: grid; gap: 3px; min-width: 0; }
.setup-copy-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px; }
.setup-copy-head strong { color: var(--df-text); font-size: 14px; }
.setup-state { color: var(--df-text-muted); font-size: 11px; }
.setup-step.is-current .setup-state { color: var(--df-accent-strong); font-weight: 650; }
.setup-copy p { margin: 0; color: var(--df-text-secondary); font-size: 12.5px; line-height: 1.6; }
.setup-action {
  display: inline-flex;
  min-height: 34px;
  align-items: center;
  gap: 5px;
  padding: 0 12px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 52%, var(--df-border-soft));
  border-radius: var(--df-radius-sm);
  color: var(--df-accent-strong);
  background: var(--df-surface-1);
  font-size: 12.5px;
  font-weight: 650;
  text-decoration: none;
  white-space: nowrap;
}
.setup-action:hover { border-color: var(--df-accent); background: color-mix(in srgb, var(--df-accent) 10%, var(--df-surface-1)); }
.setup-guest { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; margin: 0; padding: 0 12px; color: var(--df-text-muted); font-size: 12.5px; line-height: 1.6; }
.setup-guest button { min-height: 30px; padding: 0 10px; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-sm); color: var(--df-text); background: var(--df-surface-2); font-size: 12px; cursor: pointer; }
.setup-guest button:hover { border-color: var(--df-interactive); }
.setup-toggle:focus-visible, .setup-action:focus-visible, .setup-error button:focus-visible, .setup-guest button:focus-visible { outline: 2px solid var(--df-interactive-strong); outline-offset: 2px; }
.setup-error { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; color: var(--df-text-secondary); font-size: 12.5px; }
.setup-error button { min-height: 30px; padding: 0 10px; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-sm); background: var(--df-surface-2); color: var(--df-text); cursor: pointer; }
@media (max-width: 720px) {
  .setup-step { grid-template-columns: 24px minmax(0, 1fr); }
  .setup-action { grid-column: 2; justify-self: start; }
  .setup-meter { width: 100%; }
  .setup-bar { flex: 1; width: auto; }
}
@media (prefers-reduced-motion: reduce) {
  .setup-bar i { transition: none; }
}
</style>

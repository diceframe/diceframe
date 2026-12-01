<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useLocale } from '@/composables/useLocale'
import { runStoryCopy } from './copy'
import { changeStory, generateStory, loadStory, prepareStoryAdventure, storyError as errorMessage, type AiProgress, type RunStoryState, type StoryPlan, type StoryScene } from './api'
import ScriptImportDialog from '@/features/adventures/ScriptImportDialog.vue'
import type { ScriptPreview } from '@/features/adventures/scriptTypes'

const props = defineProps<{ gameKey: string; revision: number | string }>()
const emit = defineEmits<{ changed: [] }>()
const { locale } = useLocale()
const copy = computed(() => runStoryCopy(locale.value))
const state = ref<RunStoryState>(), draft = ref<StoryPlan>(), error = ref(''), busy = ref(false)
const consent = ref(false), instructions = ref(''), source = ref('gm'), progress = ref<AiProgress>()
const evidence = ref(''), nextId = ref(''), confirmed = ref(false)
const adventureId = ref(`story_${crypto.randomUUID().replaceAll('-', '').slice(0, 12)}`)
const adventurePreview = ref<ScriptPreview>(), publishedAdventure = ref('')
let controller: AbortController | undefined, generation = 0
const current = computed(() => state.value?.story.plan?.scenes.find(s => s.id === state.value?.story.current_id))
const readonly = computed(() => state.value?.finale?.status !== 'playing')
async function load() {
  const request = ++generation
  try { const result = await loadStory(props.gameKey); if (request === generation) { state.value = result; if (!result.ok) error.value = result.error || 'Unavailable' } }
  catch (e) { if (request === generation) error.value = errorMessage(e) }
}
function kindLabel(kind: string): string {
  return (copy.value.kinds as Record<string, string>)[kind] || kind
}
function scene(): StoryScene { return { id: `scene_${crypto.randomUUID().replaceAll('-', '')}`, title: '', kind: 'investigation', objective: '', description: '', public: true, exit: '', next_ids: [], hints: [] } }
function edit() {
  source.value = 'gm'
  if (state.value?.story.plan) draft.value = JSON.parse(JSON.stringify(state.value.story.plan))
  else { const first = scene(); draft.value = { format_version: 1, theme: '', party_goal: '', mode: 'guided', npc_policy: 'open', core_npcs: [], start: first.id, scenes: [first] } }
}
function addScene() {
  if (!draft.value || draft.value.scenes.length >= 24) return
  const next = scene(), previous = draft.value.scenes.at(-1)
  if (previous) previous.next_ids.push(next.id)
  draft.value.scenes.push(next)
}
function removeScene(id: string) {
  if (!draft.value || draft.value.scenes.length < 2 || draft.value.start === id) return
  draft.value.scenes = draft.value.scenes.filter(s => s.id !== id)
  draft.value.scenes.forEach(s => { s.next_ids = s.next_ids.filter(i => i !== id) })
}
async function mutate(action: string, body: object) {
  busy.value = true; error.value = ''
  const key = props.gameKey; generation++
  try { const result = await changeStory(key, action, { ...body, run_id: state.value?.run_id }); if (key !== props.gameKey) return false; if (!result.ok) throw new Error(result.error || 'Operation failed'); generation++; state.value = result; emit('changed'); return true }
  catch (e) { if (key === props.gameKey) error.value = errorMessage(e); return false }
  finally { busy.value = false }
}
async function adopt() { if (await mutate('plan', { plan: draft.value, revision: state.value?.story.revision || 0, source: source.value })) draft.value = undefined }
async function advance() {
  if (!state.value || !confirmed.value) return
  await mutate('advance', { confirmed: true, candidate: { format_version: 1, run_id: state.value.run_id, revision: state.value.story.revision,
    from_id: state.value.story.current_id, to_id: nextId.value, evidence_rounds: evidence.value.split(/[,，\s]+/).filter(Boolean).map(Number) } })
  confirmed.value = false
}
async function generate() {
  if (!consent.value || busy.value) return
  const key = props.gameKey; controller = new AbortController(); busy.value = true; error.value = ''
  try { const result = await generateStory(key, 'plan', { run_id: state.value?.run_id, token_consent: true, instructions: instructions.value }, controller.signal, p => { progress.value = p }); if (key === props.gameKey) { draft.value = result.plan; source.value = 'ai_original' } }
  catch (e) { if (!controller.signal.aborted) error.value = errorMessage(e) }
  finally { busy.value = false; progress.value = undefined }
}
async function prepareAdventure() {
  if (busy.value || !state.value?.story.plan) return
  const key = props.gameKey
  const revision = state.value.story.revision
  busy.value = true; error.value = ''; publishedAdventure.value = ''
  try {
    const result = await prepareStoryAdventure(key, { run_id: state.value.run_id, revision, directory_id: adventureId.value })
    if (key !== props.gameKey) return
    if (!result.ok) throw new Error(result.error || copy.value.couldNotPrepareAdventure)
    adventurePreview.value = result
  } catch (e) { if (key === props.gameKey) error.value = errorMessage(e) }
  finally { busy.value = false }
}
watch(() => [props.gameKey, props.revision], () => { void load() }, { immediate: true })
watch(() => props.gameKey, () => { controller?.abort(); draft.value = undefined; adventurePreview.value = undefined; publishedAdventure.value = '' })
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <details class="run-story-panel" data-testid="run-story-panel">
    <summary>{{ copy.storyPlan }} <small>{{ current?.title || copy.noPlanSandbox }}</small></summary>
    <div class="story-body">
      <p v-if="state?.adventure_bound">{{ copy.thisGameUsesIts }}</p>
      <template v-else>
        <div v-if="current" class="story-current"><strong>{{ current.title }}</strong><p>{{ current.objective }}</p><p>{{ copy.exitCondition }}{{ state?.story.exit }}</p><small>{{ copy.source }}{{ state?.story.source === 'ai_original' ? copy.aiOriginalForThis : 'GM' }}</small></div>
        <p v-if="state?.story.stall_hint" class="notice">{{ copy.stallHintGmDecides }}{{ state.story.stall_hint }}</p>
        <p v-if="!readonly">{{ copy.playingWithoutAFixed }}</p>
        <div v-if="!readonly" class="story-actions"><button data-testid="edit-plan" :disabled="busy" @click="edit">{{ copy.createEditPlan }}</button><button v-if="draft" :disabled="busy" @click="draft = undefined">{{ copy.closeDraft }}</button></div>
        <form v-if="draft && !readonly" class="story-editor" @submit.prevent="adopt">
          <label>{{ copy.theme }}<input v-model="draft.theme" maxlength="240" required></label>
          <label>{{ copy.partyGoal }}<textarea v-model="draft.party_goal" maxlength="400" required /></label>
          <div class="story-columns"><label>{{ copy.mode }}<select v-model="draft.mode"><option value="guided">{{ copy.guided }}</option><option value="sandbox">{{ copy.sandbox }}</option></select></label><label>{{ copy.npcPolicy }}<select v-model="draft.npc_policy"><option value="open">{{ copy.openAllowNewNpcs }}</option><option value="strict">{{ copy.strictAdoptNewNpc }}</option></select></label></div>
          <fieldset v-if="state?.available_npcs?.length"><legend>{{ copy.coreNpcsExistingIdentities }}</legend><label v-for="npc in state.available_npcs" :key="npc.id" class="check"><input v-model="draft.core_npcs" type="checkbox" :value="npc.id">{{ npc.name }}</label></fieldset>
          <details v-for="(item, index) in draft.scenes" :key="item.id" :open="index === 0" class="story-scene">
            <summary>{{ index + 1 }} · {{ item.title || copy.newScene }}</summary>
            <label>{{ copy.scene }}<input v-model="item.title" maxlength="160" required></label>
            <label>{{ copy.kind }}<select v-model="item.kind"><option v-for="kind in ['transition', 'investigation', 'social', 'combat', 'exploration', 'finale']" :key="kind" :value="kind">{{ kindLabel(kind) }}</option></select></label>
            <label>{{ copy.objective }}<input v-model="item.objective" maxlength="240" required></label>
            <label>{{ copy.description }}<textarea v-model="item.description" maxlength="800" /></label>
            <label class="check"><input v-model="item.public" type="checkbox">{{ copy.revealObjectiveToPlayers }}</label>
            <label>{{ copy.exitConditionGmConfirms }}<textarea v-model="item.exit" maxlength="500" required /></label>
            <label>{{ copy.alternativeRouteStallHint }}<input :value="item.hints[0] || ''" maxlength="500" @input="item.hints = [($event.target as HTMLInputElement).value]"></label>
            <fieldset><legend>{{ copy.possibleSuccessors }}</legend><label v-for="target in draft.scenes.filter(s => s.id !== item.id)" :key="target.id" class="check"><input v-model="item.next_ids" type="checkbox" :value="target.id">{{ target.title || copy.untitled }}</label></fieldset>
            <button v-if="index > 0" type="button" @click="removeScene(item.id)">{{ copy.removeScene }}</button>
          </details>
          <div class="story-actions"><button type="button" @click="addScene">{{ copy.addScene }}</button><button class="primary" type="submit" :disabled="busy">{{ copy.adoptForThisRun }}</button></div>
          <small>{{ copy.reAdoptionStartsAt }}</small>
        </form>
        <details v-if="!readonly" class="story-ai"><summary>{{ copy.draftWithAi }}</summary><label>{{ copy.instructions }}<textarea v-model="instructions" maxlength="2000" /></label><label class="check"><input v-model="consent" type="checkbox">{{ copy.generationConsumesModelTokens }}</label><div class="story-actions"><button :disabled="!consent || busy" @click="generate">{{ copy.generateDraft }}</button><button v-if="busy && controller" @click="controller.abort()">{{ copy.cancelGeneration }}</button></div><p v-if="progress" role="status">{{ copy.stage }}{{ progress.stage }} · {{ progress.completed }}/{{ progress.total }}<progress :value="progress.completed" :max="Math.max(1, progress.total)" /></p></details>
        <details v-if="current && !readonly" class="story-transition"><summary>{{ copy.confirmTransition }}</summary><p>{{ state?.story.exit }}</p><label>{{ copy.nextScene }}<select v-model="nextId"><option value="">—</option><option v-for="next in state?.story.possible_next_nodes" :key="next.id" :value="next.id">{{ next.name }}</option></select></label><label>{{ copy.evidenceRoundsCommaSeparated }}<input v-model="evidence" inputmode="numeric"></label><label class="check"><input v-model="confirmed" type="checkbox">{{ copy.iVerifiedThatCommitted }}</label><button :disabled="busy || !confirmed || !nextId || !evidence" @click="advance">{{ copy.commitTransition }}</button></details>
      </template>
      <details v-if="state?.story.plan && !state.adventure_bound" class="story-editor">
        <summary>{{ copy.createReusableAdventure }}</summary>
        <p>{{ copy.copyTheAdoptedPlan }}</p>
        <label>{{ copy.adventureIdentity }}<input v-model="adventureId" data-testid="story-adventure-id" pattern="[a-z0-9][a-z0-9_.-]*" maxlength="80"></label>
        <button data-testid="story-adventure-prepare" :disabled="busy || !/^[a-z0-9][a-z0-9_.-]*$/.test(adventureId)" @click="prepareAdventure">{{ copy.prepareAndReviewDraft }}</button>
        <p v-if="publishedAdventure" role="status">{{ copy.savedToAdventures }}{{ publishedAdventure }}</p>
      </details>
      <details v-if="state?.story.plan"><summary>{{ copy.gmDiagnostics }}</summary><p>{{ copy.planRevision }}{{ state.story.revision }}</p><p v-for="(warning, index) in state.story.warnings" :key="index" role="alert">{{ warning }}</p><pre v-if="state.story.candidate">{{ state.story.candidate }}</pre><p>{{ copy.modelProposalsAreAdvisory }}</p></details>
      <details v-if="state?.context_diagnostics?.text"><summary>{{ copy.currentStoryContext }}</summary><p>{{ copy.storyBlockLimit }}{{ state.context_diagnostics.max_chars }} · {{ copy.currentCharacters }}{{ state.context_diagnostics.used_chars }}</p><p>{{ copy.theModelContextWindow }}</p><pre>{{ state.context_diagnostics.text }}</pre></details>
      <p v-if="error" role="alert">{{ error }} <button @click="load">{{ copy.retry }}</button></p>
    </div>
    <ScriptImportDialog v-if="adventurePreview" :initial-preview="adventurePreview" @close="adventurePreview = undefined" @published="publishedAdventure = $event; adventurePreview = undefined" />
  </details>
</template>

<style scoped>
.run-story-panel { border: 1px solid var(--df-border-soft); border-radius: 8px; padding: 12px; min-width: 0; } summary { cursor: pointer; color: var(--df-text); } summary small { display: block; color: var(--df-text-secondary); margin-top: 4px; } .story-body, .story-editor, .story-scene, .story-ai, .story-transition { display: grid; gap: 12px; } .story-body { margin-top: 14px; } details:not([open]) { display: block; } label { display: grid; gap: 6px; font-size: 12px; min-width: 0; } .check { display: flex; align-items: flex-start; gap: 8px; } .check input { width: auto; flex: 0 0 auto; } input, select, textarea { width: 100%; box-sizing: border-box; } textarea { min-height: 64px; resize: vertical; } p, pre { margin: 0; overflow-wrap: anywhere; white-space: pre-wrap; } p, small { font-size: 12px; color: var(--df-text-secondary); } .story-actions { display: flex; flex-wrap: wrap; gap: 8px; } .story-columns { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; } fieldset { min-width: 0; border: 1px solid var(--df-border-soft); display: grid; gap: 8px; } legend { font-size: 12px; } progress { display: block; width: 100%; margin-top: 8px; } [role='alert'] { color: var(--df-danger-strong); } @media (max-width: 480px) { .story-columns { grid-template-columns: 1fr; } }
</style>

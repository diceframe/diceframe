<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useLocale } from '@/composables/useLocale'
import { runFinaleCopy } from './copy'
import { carryGame, changeStory, downloadRun, generateStory, loadStory, storyError as errorMessage, type AiProgress, type RunStoryState } from './api'

const props = defineProps<{ gameKey: string; revision: number | string; isGm: boolean; lifecycleStatus?: string }>()
const emit = defineEmits<{ changed: [] }>()
const { locale } = useLocale()
const copy = computed(() => runFinaleCopy(locale.value))
const state = ref<RunStoryState>(), busy = ref(false), error = ref(''), progress = ref<AiProgress>()
const epilogue = ref(''), recap = ref(''), notes = ref(''), consent = ref(false), review = ref(false), confirmed = ref(false)
const carryActors = ref<string[]>([]), nextGame = ref('')
let controller: AbortController | undefined, generation = 0, loadedJob = ''
const finale = computed(() => state.value?.finale)
const preparing = computed(() => (finale.value?.status || props.lifecycleStatus) === 'preparing')
const ended = computed(() => (finale.value?.status || props.lifecycleStatus) === 'ended')
function acceptState(result: RunStoryState) {
  const materialsChanged = result.finale.revision !== state.value?.finale.revision
  state.value = result
  error.value = ''
  if (result.finale.id !== loadedJob || materialsChanged) {
    loadedJob = result.finale.id || ''; epilogue.value = result.finale.epilogue || ''; recap.value = result.finale.recap || ''; notes.value = result.finale.gm_notes || ''; review.value = false; confirmed.value = false
  }
  if (!carryActors.value.length) carryActors.value = Object.keys(result.finale.characters || {})
  nextGame.value = result.carry_deliveries?.find(item => item.status === 'delivered')?.game_key || nextGame.value
}
async function load() {
  const request = ++generation
  try {
    const result = await loadStory(props.gameKey)
    if (request !== generation) return
    acceptState(result)
  } catch (e) { if (request === generation) error.value = errorMessage(e) }
}
async function mutate(action: string, extra: object = {}) {
  busy.value = true; error.value = ''
  generation++
  const key = props.gameKey
  try {
    const result = await changeStory(key, action, { run_id: state.value?.run_id, job_id: finale.value?.id, job_revision: finale.value?.revision, ...extra })
    if (key !== props.gameKey) return false
    if (!result.ok) throw new Error(result.error || 'Operation failed')
    generation++; acceptState(result); emit('changed'); return true
  } catch (e) { if (key === props.gameKey) error.value = errorMessage(e); return false }
  finally { busy.value = false }
}
async function saveMaterials() {
  if (await mutate('materials', { epilogue: epilogue.value, recap: recap.value, gm_notes: notes.value })) { review.value = true; confirmed.value = false }
}
async function generate() {
  if (!consent.value || busy.value) return
  const key = props.gameKey; controller = new AbortController(); busy.value = true; error.value = ''
  try {
    const draft = await generateStory(key, 'finale', { run_id: state.value?.run_id, job_id: finale.value?.id, token_consent: true }, controller.signal, p => { progress.value = p })
    if (key === props.gameKey) { epilogue.value = draft.epilogue || ''; recap.value = draft.recap || ''; review.value = false }
  } catch (e) { if (!controller.signal.aborted) error.value = errorMessage(e) }
  finally { busy.value = false; progress.value = undefined }
}
async function download(character = false, uid = '') { try { await downloadRun(props.gameKey, character, uid) } catch (e) { error.value = errorMessage(e) } }
async function intermission() { await mutate('intermission', { receipt_id: `intermission_${crypto.randomUUID()}` }) }
async function carry() {
  busy.value = true; error.value = ''
  const key = props.gameKey
  try {
    const result = await carryGame(key, { run_id: state.value?.run_id, delivery_id: `next_${finale.value?.id}`, actor_uids: carryActors.value })
    if (key !== props.gameKey) return
    if (!result.ok) throw new Error(result.error || 'Carry failed')
    nextGame.value = result.game_key
  } catch (e) { if (key === props.gameKey) error.value = errorMessage(e) }
  finally { busy.value = false }
}
watch(() => [props.gameKey, props.revision], () => { void load() }, { immediate: true })
watch(() => finale.value?.characters, characters => { if (characters && !carryActors.value.length) carryActors.value = Object.keys(characters) })
watch(() => props.gameKey, () => {
  controller?.abort(); loadedJob = ''; state.value = undefined
  carryActors.value = []; nextGame.value = ''; review.value = false; confirmed.value = false
})
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <section v-if="isGm || preparing || ended" class="run-finale" data-testid="run-finale">
    <h3>{{ ended ? copy.thisAdventureHasEnded : copy.intermissionFinale }}</h3>
    <template v-if="ended && finale">
      <h4>{{ copy.epilogue }}</h4><p class="public-text">{{ finale?.epilogue }}</p>
      <h4>{{ copy.wholeRunRecap }}</h4><p class="public-text">{{ finale?.recap }}</p>
      <p>{{ copy.thisRunIsA }}</p>
      <div class="finale-actions"><button @click="download()">{{ copy.exportRecap }}</button><button v-if="finale?.character" @click="download(true)">{{ copy.exportMySettledCharacter }}</button></div>
      <details v-if="isGm"><summary>{{ copy.settlementReceipt }}</summary><pre>{{ finale?.receipt }}</pre></details>
      <details v-if="isGm"><summary>{{ copy.carryCharactersToAnother }}</summary><p>{{ copy.createASeparateFree }}</p><label v-for="(_, uid) in finale?.characters" :key="uid" class="check"><input v-model="carryActors" type="checkbox" :value="String(uid)">{{ finale?.character_names?.[uid] || uid }} <button @click="download(true, String(uid))">{{ copy.exportCharacter }}</button></label><button :disabled="busy || !carryActors.length" @click="carry">{{ copy.createNextGameKeep }}</button><a v-if="nextGame" :href="`#/play?game=${encodeURIComponent(nextGame)}`">{{ copy.openNextGame }}</a></details>
    </template>
    <template v-else-if="preparing && !isGm"><p role="status">{{ copy.theGmIsPreparing }}</p></template>
    <template v-else-if="preparing && isGm">
      <p>{{ copy.theRunIsFrozen }}</p>
      <label>{{ copy.publicEpilogue }}<textarea v-model="epilogue" maxlength="80000" @input="review = false" /></label>
      <label>{{ copy.publicWholeRunRecap }}<textarea v-model="recap" maxlength="80000" @input="review = false" /></label>
      <label>{{ copy.privateGmNotesNot }}<textarea v-model="notes" maxlength="80000" @input="review = false" /></label>
      <label class="check"><input v-model="consent" type="checkbox">{{ copy.aiReadsTheWhole }}</label>
      <div class="finale-actions"><button :disabled="busy || !consent" @click="generate">{{ copy.draftFinaleWithAi }}</button><button v-if="busy && controller" @click="controller.abort()">{{ copy.cancelGeneration }}</button><button :disabled="busy" @click="mutate('cancel')">{{ copy.cancelFinaleAndResume }}</button></div>
      <p v-if="progress" role="status">{{ progress.stage }} · {{ progress.completed }}/{{ progress.total }}<progress :value="progress.completed" :max="Math.max(1, progress.total)" /></p>
      <button data-testid="review-finale" :disabled="busy || !epilogue.trim() || !recap.trim()" @click="saveMaterials">{{ copy.saveMaterialsAndReview }}</button>
      <div v-if="review" class="finale-review"><p>{{ copy.commitAppliesSupportedIntermission }}</p><label class="check"><input v-model="confirmed" type="checkbox">{{ copy.iReviewedThePublic }}</label><button data-testid="commit-finale" class="primary" :disabled="busy || !confirmed" @click="mutate('commit', { confirmed: true })">{{ copy.commitSettlementAndEnd }}</button></div>
    </template>
    <template v-else-if="isGm && state?.ok">
      <details v-if="state?.growth?.supported"><summary>{{ copy.skillDevelopmentMarks }} · {{ state.growth.pending.length }}</summary><p>{{ copy.marksComeFromSettled }}</p><ul><li v-for="(mark, index) in state.growth.pending" :key="index">{{ mark.actor_uid }} · {{ mark.label }}</li></ul><button :disabled="busy || !state.growth.pending.length || !!state.blockers?.length" @click="intermission">{{ copy.settleIntermissionGrowth }}</button></details>
      <p>{{ copy.resolveActionsCombatChecks }}</p>
      <ul v-if="state?.blockers?.length"><li v-for="problem in state.blockers" :key="problem">{{ problem }}</li></ul>
      <button :disabled="busy || !!state?.blockers?.length" @click="mutate('prepare')">{{ copy.prepareToEndThis }}</button>
    </template>
    <p v-else>{{ copy.loadingTheCurrentRun }}</p>
    <p v-if="error" role="alert">{{ error }} <button @click="load">{{ copy.retry }}</button></p>
  </section>
</template>

<style scoped>
.run-finale { display: grid; gap: 12px; min-width: 0; padding: 14px; border: 1px solid var(--df-border-soft); border-radius: 8px; } h3, h4, p, pre { margin: 0; overflow-wrap: anywhere; } h3 { font-size: 15px; } h4 { font-size: 13px; } p, li { font-size: 12px; line-height: 1.6; color: var(--df-text-secondary); } label { display: grid; gap: 6px; font-size: 12px; } textarea { width: 100%; min-height: 100px; box-sizing: border-box; resize: vertical; } .check { display: flex; gap: 8px; align-items: flex-start; } .check input { width: auto; flex: 0 0 auto; } .finale-actions { display: flex; gap: 8px; flex-wrap: wrap; } .finale-review { display: grid; gap: 12px; padding: 12px; border: 1px solid var(--df-border-soft); border-radius: 8px; } .public-text, pre { white-space: pre-wrap; } pre { max-height: 240px; overflow: auto; font-size: 11px; } details { min-width: 0; } details[open] > :not(summary) { margin-top: 10px; } progress { display: block; width: 100%; } [role='alert'] { color: var(--df-danger-strong); }
</style>

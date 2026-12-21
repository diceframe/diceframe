import { ref } from 'vue'
import { defineStore } from 'pinia'

export type InstallTaskKind =
  | 'plugin-install'
  | 'plugin-update'
  | 'module-install'
  | 'module-update'
  | 'embedding-install'
  | 'kokoro-runtime'
  | 'kokoro-model'

export interface InstallTaskMeta {
  kind: InstallTaskKind
  id: string
  label: string
}

export interface InstallTask extends InstallTaskMeta {
  key: string
  state: 'running' | 'done' | 'failed'
  startedAt: number
  finishedAt: number
  error: string
}

const KEEP_FINISHED = 30
const COMPLETION_BATCH_MS = 60

export const useInstallTaskStore = defineStore('install-tasks', () => {
  const tasks = ref<Record<string, InstallTask>>({})
  const completionTick = ref(0)
  const inFlight = new Map<string, Promise<unknown>>()
  let tickTimer: ReturnType<typeof setTimeout> | null = null

  function taskFor(key: string): InstallTask | null {
    return tasks.value[key] || null
  }

  function isRunning(key: string): boolean {
    return tasks.value[key]?.state === 'running'
  }

  function runningTasks(kinds?: InstallTaskKind[]): InstallTask[] {
    return Object.values(tasks.value).filter(
      task => task.state === 'running' && (!kinds || kinds.includes(task.kind)),
    )
  }

  function hasRunning(kinds?: InstallTaskKind[]): boolean {
    return runningTasks(kinds).length > 0
  }

  function noteCompletion(): void {
    if (tickTimer) return
    tickTimer = setTimeout(() => {
      tickTimer = null
      completionTick.value += 1
    }, COMPLETION_BATCH_MS)
  }

  function prune(): void {
    const finished = Object.values(tasks.value)
      .filter(task => task.state !== 'running')
      .sort((a, b) => a.finishedAt - b.finishedAt)
    if (finished.length <= KEEP_FINISHED) return
    const dropped = new Set(finished.slice(0, finished.length - KEEP_FINISHED).map(task => task.key))
    const next: Record<string, InstallTask> = {}
    for (const [key, task] of Object.entries(tasks.value)) {
      if (!dropped.has(key)) next[key] = task
    }
    tasks.value = next
  }

  function start<T>(key: string, meta: InstallTaskMeta, worker: () => Promise<T>): Promise<T> {
    const existing = inFlight.get(key)
    if (existing) return existing as Promise<T>
    const task: InstallTask = {
      key,
      ...meta,
      state: 'running',
      startedAt: Date.now(),
      finishedAt: 0,
      error: '',
    }
    tasks.value = { ...tasks.value, [key]: task }
    const promise = (async () => {
      try {
        const result = await worker()
        tasks.value = {
          ...tasks.value,
          [key]: { ...task, state: 'done', finishedAt: Date.now() },
        }
        noteCompletion()
        prune()
        return result
      } catch (err) {
        tasks.value = {
          ...tasks.value,
          [key]: {
            ...task,
            state: 'failed',
            finishedAt: Date.now(),
            error: err instanceof Error ? err.message : String(err),
          },
        }
        noteCompletion()
        prune()
        throw err
      } finally {
        inFlight.delete(key)
      }
    })()
    inFlight.set(key, promise)
    return promise
  }

  return {
    tasks,
    completionTick,
    taskFor,
    isRunning,
    runningTasks,
    hasRunning,
    start,
  }
})

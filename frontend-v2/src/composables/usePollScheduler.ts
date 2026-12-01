import { onBeforeUnmount, onMounted } from 'vue'

interface Task {
  run: () => void
  interval: number
  active: () => boolean
  nextDue: number
}

const tasks = new Set<Task>()
// Lazy ticker: tests swap fake/real timers between cases, so a module-lifetime interval would leak fake timer ids.
let ticker: number | undefined

function hidden(): boolean {
  return typeof document !== 'undefined'
    && (document.hidden || document.visibilityState === 'hidden')
}

function tick(): void {
  // A hidden tab keeps accumulating due work but must not hit the API; when it
  // becomes visible again the overdue tasks fire on the next tick.
  if (hidden()) return
  const now = Date.now()
  for (const task of tasks) {
    if (now < task.nextDue) continue
    task.nextDue = now + task.interval
    if (task.active()) task.run()
  }
}

/**
 * Registers one periodic task on the shared 1s ticker. All polling sites in a
 * page share a single interval, and the ticker only exists while at least one
 * task is mounted. `active` gates the work without unregistering the task.
 */
export function useScheduledPoll(run: () => void, intervalMs: number, active: () => boolean = () => true) {
  const task: Task = { run, interval: intervalMs, active, nextDue: 0 }
  onMounted(() => {
    task.nextDue = Date.now() + intervalMs
    tasks.add(task)
    if (ticker === undefined) ticker = window.setInterval(tick, 1000)
  })
  onBeforeUnmount(() => {
    tasks.delete(task)
    if (tasks.size === 0 && ticker !== undefined) {
      window.clearInterval(ticker)
      ticker = undefined
    }
  })
  return {
    pollNow(): void { task.nextDue = 0 },
  }
}
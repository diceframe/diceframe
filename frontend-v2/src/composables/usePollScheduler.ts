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

function tick(): void {
  if (document.visibilityState === 'hidden') return
  const now = Date.now()
  for (const task of tasks) {
    if (now < task.nextDue) continue
    task.nextDue = now + task.interval
    if (task.active()) task.run()
  }
}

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
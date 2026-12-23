/**
 * Concurrency/lifecycle gate for tactical scene state: epoch guards for async
 * loads, serialized mutations, and stale-response checks bound to the current game.
 */
export interface TacticalSceneGate {
  reset: () => void
  isCurrent: (key: string, targetEpoch: number) => boolean
  enqueue: <T>(task: () => Promise<T>) => Promise<T>
  runForGame: (task: (key: string, targetEpoch: number) => Promise<void>) => Promise<void>
  trackLoad: (key: string, loader: (isCurrentLoad: () => boolean) => Promise<void>) => Promise<void>
}

export function createTacticalSceneGate(getKey: () => string): TacticalSceneGate {
  let epoch = 0
  let loadSeq = 0
  let pendingLoad: Promise<void> | null = null
  let mutationQueue: Promise<void> = Promise.resolve()

  function isCurrent(key: string, targetEpoch: number): boolean {
    return getKey() === key && epoch === targetEpoch
  }

  function reset(): void {
    epoch += 1
    loadSeq += 1
    pendingLoad = null
    mutationQueue = Promise.resolve()
  }

  function enqueue<T>(task: () => Promise<T>): Promise<T> {
    const run = mutationQueue.then(task, task)
    mutationQueue = run.then(() => undefined, () => undefined)
    return run
  }

  async function runForGame(task: (key: string, targetEpoch: number) => Promise<void>): Promise<void> {
    const key = getKey()
    if (!key) return
    const targetEpoch = epoch
    await enqueue(async () => {
      if (!isCurrent(key, targetEpoch)) return
      if (pendingLoad) {
        try { await pendingLoad } catch { /* ignore */ }
      }
      if (!isCurrent(key, targetEpoch)) return
      await task(key, targetEpoch)
    })
  }

  function trackLoad(key: string, loader: (isCurrentLoad: () => boolean) => Promise<void>): Promise<void> {
    const targetEpoch = epoch
    const seq = ++loadSeq
    const isCurrentLoad = () => isCurrent(key, targetEpoch) && seq === loadSeq
    const run = loader(isCurrentLoad)
    pendingLoad = run
    void run.finally(() => {
      if (pendingLoad === run) pendingLoad = null
    }).catch(() => { /* load errors are handled by the loader */ })
    return run
  }

  return { reset, isCurrent, enqueue, runForGame, trackLoad }
}

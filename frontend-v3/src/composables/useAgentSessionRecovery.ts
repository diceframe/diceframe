import { onBeforeUnmount } from 'vue'
import { getAssistantAgentSession, type AgentSessionSnapshot } from '@/features/assistant/api'

/** Only read snapshots. Never retry a write or submit an approval a second time. */
export function useAgentSessionRecovery() {
  let timer: ReturnType<typeof setTimeout> | undefined
  let generation = 0

  function stop() {
    generation++
    clearTimeout(timer)
  }

  function start(sid: string, current: () => boolean,
    apply: (snap: AgentSessionSnapshot, running: boolean) => boolean, expired: () => void) {
    stop()
    const id = generation
    const active = () => id === generation && current()
    let delay = 1000
    async function poll() {
      if (!active()) return
      let snap: AgentSessionSnapshot
      try {
        snap = await getAssistantAgentSession(sid)
      } catch (err) {
        if (!active()) return
        const { status, code } = (err ?? {}) as { status?: number; code?: string }
        if ((status === 404 && code === 'agent_session_not_found') || (status === 403 && code === 'agent_forbidden')) {
          expired()
          return
        }
        timer = setTimeout(poll, delay)
        delay = Math.min(8000, delay * 2)
        return
      }
      if (!active() || snap?.session_id !== sid) return
      const running = snap.status === 'running' || snap.status === 'executing'
        || (!snap.status && snap.task?.status === 'running')
      const accepted = apply(snap, running)
      delay = 1000
      if ((running || !accepted) && active()) timer = setTimeout(poll, delay)
    }
    void poll()
  }

  onBeforeUnmount(stop)
  return { start, stop }
}

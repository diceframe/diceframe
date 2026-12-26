import type { WebRtcTransport } from '@/peer/transport/WebRtcTransport'

export interface PendingGameRequest {
  peerId: string
  resolve: (payload: Record<string, unknown>) => void
  reject: (error: Error) => void
  timer: number
}

interface PendingIceItem {
  candidate?: RTCIceCandidateInit
  complete: boolean
}

const MAX_PENDING_ICE_PER_PEER = 64

export class PendingIceQueue {
  private readonly items = new Map<string, PendingIceItem[]>()

  push(remotePeerId: string, item: PendingIceItem): void {
    const queue = this.items.get(remotePeerId) ?? []
    if (queue.length < MAX_PENDING_ICE_PER_PEER) {
      queue.push(item)
      this.items.set(remotePeerId, queue)
    }
  }

  async flush(remotePeerId: string, transport: WebRtcTransport): Promise<void> {
    const queue = this.items.get(remotePeerId)
    if (!queue) return
    this.items.delete(remotePeerId)
    for (const item of queue) {
      if (item.complete) await transport.completeRemoteIce()
      else if (item.candidate) await transport.addRemoteCandidate(item.candidate)
    }
  }

  delete(remotePeerId: string): void {
    this.items.delete(remotePeerId)
  }

  clear(): void {
    this.items.clear()
  }
}

export class PendingRequestMap {
  private readonly items = new Map<string, PendingGameRequest>()

  get size(): number {
    return this.items.size
  }

  set(id: string, entry: PendingGameRequest): void {
    this.items.set(id, entry)
  }

  take(id: string, peerId?: string): PendingGameRequest | null {
    const pending = this.items.get(id)
    if (!pending || (peerId && pending.peerId !== peerId)) return null
    window.clearTimeout(pending.timer)
    this.items.delete(id)
    return pending
  }

  delete(id: string): void {
    const pending = this.items.get(id)
    if (pending) {
      window.clearTimeout(pending.timer)
      this.items.delete(id)
    }
  }

  rejectAll(detail: string, peerId?: string): void {
    for (const [requestId, pending] of this.items) {
      if (peerId && pending.peerId !== peerId) continue
      window.clearTimeout(pending.timer)
      this.items.delete(requestId)
      pending.reject(new Error(detail))
    }
  }
}

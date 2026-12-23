import { ref } from 'vue'
import { api } from '@/api/client'
import type { TownOnlinePeer, TownSaveData } from '../types'

export interface RoomSocketDeps {
  activeTownId: { value: string }
  serverOnline: { value: boolean }
  applyServerState: (next: TownSaveData | null | undefined) => void
}

export function createRoomSocket(deps: RoomSocketDeps) {
  const selfPeerId = ref<string>('')
  const onlinePeers = ref<TownOnlinePeer[]>([])
  let roomWs: WebSocket | null = null
  let lastWsMoveSent = 0

  function disconnectRoomWs() {
    if (roomWs) {
      roomWs.close()
      roomWs = null
    }
    onlinePeers.value = []
    selfPeerId.value = ''
  }

  function connectRoomWs(townId: string, shareCode = '') {
    disconnectRoomWs()
    if (typeof window === 'undefined' || !deps.serverOnline.value) return
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const openSocket = (query: string) => {
      if (deps.activeTownId.value && deps.activeTownId.value !== townId) return
      const url = `${proto}//${window.location.host}/ws/town/${encodeURIComponent(townId)}${query}`
      try {
        const ws = new WebSocket(url)
        roomWs = ws
        ws.onmessage = (ev) => {
          try {
            const msg = JSON.parse(String(ev.data)) as Record<string, unknown>
            if (msg.type === 'welcome') {
              selfPeerId.value = String(msg.peerId || '')
              onlinePeers.value = Array.isArray(msg.peers) ? (msg.peers as TownOnlinePeer[]) : []
            } else if (msg.type === 'peers_updated') {
              onlinePeers.value = Array.isArray(msg.peers) ? (msg.peers as TownOnlinePeer[]) : []
            } else if (msg.type === 'peer_moved') {
              const pid = String(msg.peerId || '')
              const peer = onlinePeers.value.find(p => p.peerId === pid)
              if (peer) {
                peer.tx = Number(msg.tx ?? peer.tx)
                peer.ty = Number(msg.ty ?? peer.ty)
              }
            } else if (msg.type === 'state_sync' && msg.state && typeof msg.state === 'object') {
              deps.applyServerState(msg.state as TownSaveData)
            }
          } catch {
            // Ignore malformed ws messages
          }
        }
      } catch {
        roomWs = null
      }
    }
    if (shareCode) {
      openSocket(`?share=${encodeURIComponent(shareCode)}`)
      return
    }
    void api<{ ok?: boolean; ticket?: string }>(`/town/saves/${encodeURIComponent(townId)}/ws-ticket`, { method: 'POST', body: '{}' })
      .then((res) => { openSocket(res?.ticket ? `?ticket=${encodeURIComponent(res.ticket)}` : '') })
      .catch(() => { openSocket('') })
  }

  function broadcastLocalMove(tx: number, ty: number) {
    if (!roomWs || roomWs.readyState !== WebSocket.OPEN) return
    const now = Date.now()
    if (now - lastWsMoveSent < 140) return
    lastWsMoveSent = now
    roomWs.send(JSON.stringify({ type: 'move', tx, ty }))
  }

  return { selfPeerId, onlinePeers, connectRoomWs, disconnectRoomWs, broadcastLocalMove }
}

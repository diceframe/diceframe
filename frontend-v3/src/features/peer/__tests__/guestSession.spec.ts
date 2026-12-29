import { beforeEach, describe, expect, it } from 'vitest'
import {
  buildGuestRelayEventsUrl,
  buildGuestRelayProxyUrl,
  guestRelayHandlesPath,
  listRecentFriendRooms,
  removeRecentFriendRoom,
  saveRecentFriendRoom,
  setActiveGuestRelaySession,
  updateRecentFriendRoomActor,
} from '../guestSession'

describe('features/peer/guestSession', () => {
  beforeEach(() => {
    localStorage.clear()
    setActiveGuestRelaySession(null)
  })

  it('routes only the invited game and read-only rules paths through active guest relay', () => {
    setActiveGuestRelaySession({
      sessionId: 'sid_123',
      streamToken: 'st_secret',
      remoteOrigin: 'http://192.168.1.8:18000',
      gameKey: 'web|friend',
      worldName: 'Tavern',
      inviteUrl: 'http://192.168.1.8:18000/#/join?game=web%7Cfriend&share=1',
      hasRoomPassword: false,
      routePath: '/join',
      connectedAt: Date.now(),
    })

    expect(guestRelayHandlesPath('/games/web%7Cfriend/log')).toBe(true)
    expect(guestRelayHandlesPath('/rules/dnd2024_srd/builder')).toBe(true)
    expect(guestRelayHandlesPath('/games/other_local_game/log')).toBe(false)
    expect(guestRelayHandlesPath('/config')).toBe(false)

    expect(buildGuestRelayProxyUrl('/games/web%7Cfriend/action')).toBe(
      '/api/guest-relay/sessions/sid_123/proxy/api/games/web%7Cfriend/action',
    )
    expect(buildGuestRelayProxyUrl('/config')).toBeNull()
    expect(buildGuestRelayEventsUrl('tk1', 'r2.p0.a1.s1')).toBe(
      '/api/guest-relay/sessions/sid_123/events?relay_token=st_secret&ticket=tk1&cursor=r2.p0.a1.s1',
    )
  })

  it('saves, updates actor name, and removes local recent friend rooms', () => {
    saveRecentFriendRoom({
      kind: 'link',
      gameKey: 'g1',
      worldName: 'Mist Harbour',
      remoteOrigin: 'https://friend.example.com',
      inviteUrl: 'https://friend.example.com/#/join?game=g1&share=1',
    })
    updateRecentFriendRoomActor('g1', 'https://friend.example.com', 'Lyra')
    const rooms = listRecentFriendRooms()
    expect(rooms).toHaveLength(1)
    expect(rooms[0]!.actorName).toBe('Lyra')

    const afterRemove = removeRecentFriendRoom(rooms[0]!.id)
    expect(afterRemove).toHaveLength(0)
  })
})

import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { GameDetail } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import PlayWaitingNotice from '../PlayWaitingNotice.vue'

const self = { user_id: 'u1', character_name: 'Aria' }
const other = { user_id: 'u2', character_name: 'Bryn' }
const game: GameDetail = {
  game_key: 'g1', state: 'active_action', solo_mode: false, viewer: { kind: 'seat', uid: self.user_id },
  multiplayer: { player_count: 3, waiting_players: [self, other], ai_players: [{ user_id: 'u3', character_name: 'Cy' }] },
}

describe('round waiting notice', () => {
  it('follows the server list through submission and completion without inferring seats', async () => {
    const { t } = useAppLocale()
    const page = mount(PlayWaitingNotice, { props: { game } })
    expect(page.get('[role="status"]').text()).toContain(t('you'))
    expect(page.text()).toContain(other.character_name)
    expect(page.text()).not.toContain('Cy')
    await page.setProps({ game: { ...game, multiplayer: { ...game.multiplayer, waiting_players: [other] } } })
    expect(page.text()).toBe(t('waitingPlayersNotice', { names: other.character_name }))
    await page.setProps({ game: { ...game, multiplayer: { ...game.multiplayer, waiting_players: [] } } })
    expect(page.find('[role="status"]').exists()).toBe(false)
    page.unmount()
  })

  it('shows names to the GM and never falls back to opaque user IDs', () => {
    const page = mount(PlayWaitingNotice, { props: { game: {
      ...game, viewer: { kind: 'gm' },
      multiplayer: { player_count: 2, waiting_players: [self, { user_id: 'secret-id', character_name: 'secret-id' }] },
    } } })
    expect(page.text()).toContain(self.character_name)
    expect(page.text()).not.toContain('secret-id')
    page.unmount()
  })

  it.each([
    { solo_mode: true }, { state: 'paused' }, { state: 'waiting' }, { state: 'ended' },
    { pending_player_roll: { token: 'test', checks: [] } },
    { pending_luck_decisions: [{}] }, { pending_push_decisions: [{}] },
    { viewer: { kind: 'outsider' } }, { multiplayer: undefined },
    { multiplayer: { player_count: 1, waiting_players: [self] } },
    { multiplayer: { ...game.multiplayer, state: 'paused' } },
  ])('hides stale or inapplicable waiting data %o', override => {
    const page = mount(PlayWaitingNotice, { props: { game: { ...game, ...override } } })
    expect(page.find('[role="status"]').exists()).toBe(false)
    page.unmount()
  })
})

import { appPath, E2E_ROOM_GAME_KEY, expect, test } from './support'

test('investigation rail is content-driven and the party panel stays scrollable', async ({ page, t }) => {
  let hasContent = false
  await page.route('**/api/games/*/investigation*', route => route.fulfill({ json: {
    ok: true, investigation: { items: [] }, share_recipients: [],
  } }))
  await page.route('**/api/games/*/puzzles*', route => route.fulfill({ json: {
    ok: true,
    puzzles: hasContent ? [{
      puzzle_id: 'locker', title: 'Locker', prompt: 'Enter a combination', kind: 'code_lock',
      status: 'active', max_attempts: 3, attempts_used: 0, options: [], solved_by: '',
    }] : [],
  } }))
  await page.route('**/api/games/*/party-splits*', route => route.fulfill({ json: {
    ok: true, party_splits: {
      schema_version: 1, fact_epoch: 1, split_active: true,
      groups: { dock: { group_id: 'dock', location: 'Dock', clock_minute: 100, member_uids: ['e2e-gm'] } },
      messages: [{ message_id: 'msg', sender_uid: 'e2e-player', recipient_uid: 'e2e-gm',
        channel: 'telegram', text: 'Received. '.repeat(36), delivered: true, sent_minute: 95, deliver_at_minute: 100 }],
    },
  } }))
  const rail = page.locator('[data-guide-target="play-rail"]')
  const investigation = rail.locator('[data-testid="investigation-tab"]')
  const url = appPath('/play?game=' + encodeURIComponent(E2E_ROOM_GAME_KEY))
  await page.goto(url)
  await expect(rail).toBeVisible()
  await expect(investigation).toHaveCount(0)
  hasContent = true
  await page.reload()
  await expect(investigation).toBeVisible()
  await investigation.click()
  await expect(page.getByTestId('puzzle-item-locker')).toBeVisible()
  await page.setViewportSize({ width: 1280, height: 720 })
  await rail.getByRole('button', { name: t('party'), exact: true }).click()
  const panel = page.getByTestId('party-split-panel')
  await expect(panel).toBeVisible()
  await expect(panel).not.toContainText('telegram')
  await expect(page.getByTestId('puzzle-item-locker')).toHaveCount(0)
  await expect(page.getByTestId('personal-perception-banner')).toHaveCount(0)
  expect(await panel.evaluate(el => el.scrollHeight <= el.clientHeight + 1)).toBe(true)
  await page.setViewportSize({ width: 390, height: 844 })
  if (!await panel.isVisible()) await rail.locator('button[title="' + t('party') + '"]').click()
  await expect(panel).toBeVisible()
  expect(await panel.evaluate(el => el.scrollHeight <= el.clientHeight + 1)).toBe(true)
})

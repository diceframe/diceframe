import {
  appPath,
  E2E_ROOM_GAME_KEY,
  E2E_ROOM_WORLD_NAME,
  expect,
  expectNoHorizontalOverflow,
  test,
} from './support'

test.describe('play workspace', () => {
  test('renders a seeded tabletop game from its game key', async ({ page, t, pageErrors }) => {
    await page.goto(appPath(`/play?game=${encodeURIComponent(E2E_ROOM_GAME_KEY)}`))

    // Header carries the game's world name; the tabletop workspace renders its
    // rail, sidebar, chronicle and composer once the save detail loads.
    await expect(page.getByRole('heading', { level: 1, name: E2E_ROOM_WORLD_NAME, exact: true })).toBeVisible()
    const rail = page.locator('[data-guide-target="play-rail"]')
    await expect(rail).toBeVisible()
    await expect(rail.getByRole('button', { name: t('character'), exact: true })).toBeVisible()
    await expect(rail.getByRole('button', { name: t('scene'), exact: true })).toBeVisible()

    const chronicle = page.locator('[data-guide-target="play-chronicle"]')
    await expect(chronicle).toBeVisible()
    // Seeded round-1 log from scripts/prepare_e2e_data.py.
    await expect(chronicle.getByText('The road is quiet.').first()).toBeVisible()
    await expect(chronicle.getByText('Inspect the gate.').first()).toBeVisible()

    const composer = page.locator('[data-guide-target="play-composer"]')
    await expect(composer).toBeVisible()
    await expect(composer.locator('textarea')).toBeVisible()

    await expectNoHorizontalOverflow(page, 'play')
    expect(pageErrors).toEqual([])
  })

  test('entering a seeded save from the overview opens the play workspace', async ({ page, t }) => {
    await page.goto(appPath('/overview'))

    const card = page.getByRole('article')
      .filter({ has: page.getByRole('heading', { name: E2E_ROOM_WORLD_NAME, exact: true }) })
      .first()
    await expect(card).toBeVisible()
    await card.getByRole('heading', { name: E2E_ROOM_WORLD_NAME, exact: true }).click()

    await expect(page).toHaveURL(/#\/play\?game=/)
    await expect(page.getByRole('heading', { level: 1, name: E2E_ROOM_WORLD_NAME, exact: true })).toBeVisible()
    await expect(page.locator('[data-guide-target="play-chronicle"]')).toBeVisible()
    await expect(page.locator('[data-guide-target="play-composer"] textarea')).toBeVisible()
    await expect(page.locator('[data-guide-target="play-rail"]').getByRole('button', { name: t('scene'), exact: true })).toBeVisible()
  })
})

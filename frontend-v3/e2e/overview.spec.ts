import {
  appPath,
  E2E_LORE_WORLD_NAME,
  E2E_ROOM_WORLD_NAME,
  expect,
  expectNoHorizontalOverflow,
  test,
} from './support'

test.describe('overview', () => {
  test('renders the seeded saves and navigates to settings', async ({ page, appLocale, t, pageErrors }) => {
    await page.goto(appPath('/overview'))

    await expect(page.getByRole('main')).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('lang', appLocale)
    await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()

    // Seeded saves (scripts/prepare_e2e_data.py) render as overview cards.
    await expect(page.getByRole('heading', { name: E2E_LORE_WORLD_NAME, exact: true }).first()).toBeVisible()
    await expect(page.getByRole('heading', { name: E2E_ROOM_WORLD_NAME, exact: true }).first()).toBeVisible()
    await expect(page.getByRole('button', { name: t('enterGame'), exact: true }).first()).toBeVisible()

    await expectNoHorizontalOverflow(page, 'overview')

    // Sidebar navigation to settings.
    await page.getByRole('link', { name: t('settings'), exact: true }).click()
    await expect(page).toHaveURL(/#\/settings/)
    await expect(page.getByRole('heading', { level: 1, name: t('settingsSectionApi'), exact: true })).toBeVisible()
    await expect(page.getByRole('heading', { name: E2E_LORE_WORLD_NAME, exact: true })).toHaveCount(0)

    expect(pageErrors).toEqual([])
  })
})

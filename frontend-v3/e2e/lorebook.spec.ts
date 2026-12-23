import {
  appPath,
  E2E_LORE_WORLD_ID,
  E2E_LORE_WORLD_NAME,
  expect,
  expectNoHorizontalOverflow,
  test,
} from './support'

test.describe('lorebook', () => {
  test('lists the migrated golden world entries', async ({ page, t, pageErrors }) => {
    await page.goto(appPath('/lorebook'))

    await expect(page.getByRole('heading', { level: 1, name: t('lorebook'), exact: true })).toBeVisible()

    // Show every content language so the zh-CN golden world is selectable in both projects.
    await page.getByLabel(t('contentLanguageFilter'), { exact: true }).selectOption('all')

    const worldSelect = page.getByLabel(t('worldsTitle'), { exact: true })
    await expect(worldSelect).toBeVisible()
    const goldenOption = worldSelect.locator(`option[value="${E2E_LORE_WORLD_ID}"]`)
    await expect(goldenOption).toHaveCount(1)
    await expect(goldenOption).toHaveText(E2E_LORE_WORLD_NAME)
    await worldSelect.selectOption(E2E_LORE_WORLD_ID)

    // Legacy v4 rows migrated by the real server startup: 旧城门 / 封印纹章 / GM 密档.
    const entryList = page.locator('[data-guide-target="lore-entries"]')
    await expect(entryList.getByText('旧城门', { exact: true }).first()).toBeVisible()
    await expect(entryList.getByText('封印纹章', { exact: true }).first()).toBeVisible()
    await expect(entryList.getByText('GM 密档', { exact: true }).first()).toBeVisible()

    await expectNoHorizontalOverflow(page, 'lorebook')
    expect(pageErrors).toEqual([])
  })
})

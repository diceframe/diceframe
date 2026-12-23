import { appPath, expect, expectNoHorizontalOverflow, test } from './support'

test.describe('settings', () => {
  test('renders panes and switches between sections', async ({ page, t, pageErrors }) => {
    await page.goto(appPath('/settings'))

    await expect(page.getByRole('heading', { level: 1, name: t('settingsSectionApi'), exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: t('providerAdd') }).first()).toBeVisible()

    // Switch to Model Routing: pane content and the section heading change.
    await page.getByRole('button', { name: t('settingsSectionModels'), exact: true }).click()
    await expect(page).toHaveURL(/section=models/)
    await expect(page.getByRole('heading', { level: 1, name: t('settingsSectionModels'), exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: t('modelRoutingSave'), exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: t('providerAdd') })).toHaveCount(0)

    // Switch to About (infrastructure pane).
    await page.getByRole('button', { name: t('settingsGroupAbout'), exact: true }).click()
    await expect(page).toHaveURL(/section=about/)
    await expect(page.getByRole('heading', { level: 1, name: t('settingsGroupAbout'), exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: t('modelRoutingSave'), exact: true })).toHaveCount(0)

    await expectNoHorizontalOverflow(page, 'settings')
    expect(pageErrors).toEqual([])
  })
})

import { appPath, expect, expectNoHorizontalOverflow, test } from './support'

test.describe('create wizard', () => {
  test('renders step one and switches launch modes', async ({ page, t, pageErrors }) => {
    await page.goto(appPath('/create'))

    await expect(page.getByRole('heading', { level: 1, name: t('createNewGame'), exact: true })).toBeVisible()

    const templateMode = page.getByRole('button', { name: t('launchModeTemplate'), exact: true })
    const customMode = page.getByRole('button', { name: t('launchModeCustom'), exact: true })
    await expect(templateMode).toBeVisible()
    await expect(customMode).toBeVisible()
    await expect(page.getByRole('button', { name: t('launchModeAdventure'), exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: t('launchModeSeed'), exact: true })).toBeVisible()

    // Custom-world mode exposes the AI world crafting action.
    const craftWorld = page.getByRole('button', { name: t('aiGenerateWorld'), exact: true })
    await expect(craftWorld).toHaveCount(0)
    await customMode.click()
    await expect(craftWorld).toBeVisible()

    // Back to the template picker.
    await templateMode.click()
    await expect(craftWorld).toHaveCount(0)
    await expect(page.locator('[data-guide-target="create-rules"]')).toBeVisible()

    await expectNoHorizontalOverflow(page, 'create')
    expect(pageErrors).toEqual([])
  })
})

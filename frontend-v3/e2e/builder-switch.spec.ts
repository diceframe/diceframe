import { appPath, expect, test } from './support'

test.describe('D&D 2024 builder switch guardrails', () => {
  test('fighter preset switched to level-1 paladin clears fighting style and completes creation', async ({ page, t, pageErrors }) => {
    const heroName = `E2E Paladin ${Date.now()}`

    await page.goto(appPath('/characters'))
    await expect(page.getByRole('heading', { level: 1, name: t('characterManagement'), exact: true })).toBeVisible()

    // Open New Character Card modal and choose the D&D 2024 authoritative builder.
    await page.getByRole('button', { name: t('newCharacterCard'), exact: true }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    const ruleSelect = dialog.locator('select').first()
    await expect(ruleSelect).toBeVisible()
    await ruleSelect.selectOption('dnd2024_srd')

    const builder = dialog.getByTestId('authoritative-character-builder')
    await expect(builder).toBeVisible()

    // 1) Apply Fighter preset (carries class_feature_feat_choices.fighting_style = feat:defense).
    const fighterPreset = builder.getByTestId('quick-preset-stalwart_guardian')
    await expect(fighterPreset).toBeVisible()
    await fighterPreset.click()

    // Level-1 Fighter displays the Fighting Style picker.
    await expect(builder.getByTestId('builder-fighting-style')).toBeVisible()

    // 2) Ensure Guided mode and switch class to level-1 Paladin.
    await builder.getByTestId('builder-mode-guided').click()
    await builder.getByPlaceholder(t('characterNamePlaceholder')).fill(heroName)
    await builder.getByTestId('builder-class-class:paladin').click()

    // Level-1 Paladin does not have Fighting Style; picker disappears with no dead-end.
    await expect(builder.getByTestId('builder-fighting-style')).toHaveCount(0)

    // 3) Fill newly required Paladin choices on Step 3 via Auto-Fill Recommended.
    await builder.getByTestId('builder-step-3').click()
    await builder.getByRole('button', { name: t('builderAutoFillRecommended'), exact: true }).click()

    // 4) Review on Step 4: zero validation issues (no fighting style error) and commit enabled.
    await builder.getByTestId('builder-step-4').click()
    const validationSummary = builder.getByTestId('builder-validation-summary')
    await expect(validationSummary).toContainText(t('builderReadySummary'))
    await expect(validationSummary).not.toContainText(/fighting style|战斗风格/i)

    const commitButton = builder.getByRole('button', { name: t('createSeatCommitAuthoritative'), exact: true })
    await expect(commitButton).toBeEnabled()
    await commitButton.click()

    // Modal closes and the created character card appears in the vault.
    await expect(builder).toHaveCount(0)
    await expect(page.getByText(heroName, { exact: true })).toBeVisible()
    expect(pageErrors).toEqual([])
  })
})

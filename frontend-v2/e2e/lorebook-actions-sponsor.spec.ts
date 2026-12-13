import { expect, test } from './fixtures'

test('content recovery sits beside AI generation and remains usable', async ({ page }, info) => {
  await page.goto('/#/lorebook?world=freeform_sandbox')
  const tools = page.locator('.lore-tools')
  const generate = tools.getByRole('button', { name: 'AI 生成', exact: true })
  const recovery = tools.getByTestId('content-recovery-open')
  await expect(generate).toBeVisible()
  await expect(recovery).toBeVisible()
  const generateBox = await generate.boundingBox()
  const recoveryBox = await recovery.boundingBox()
  expect(Math.abs(generateBox!.y - recoveryBox!.y)).toBeLessThanOrEqual(1)
  expect(recoveryBox!.x).toBeGreaterThanOrEqual(generateBox!.x + generateBox!.width)
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1)
  await tools.screenshot({ path: info.outputPath('lorebook-content-actions.png'), scale: 'css' })
  await recovery.click()
  await expect(page.getByRole('dialog', { name: '内容撤销 / 回收站', exact: true })).toBeVisible()
})

test('Support the Project CTA links to the Afdian sponsor page', async ({ page }) => {
  await page.goto('/#/settings?section=about')
  const sponsor = page.locator('.sponsor-cta')
  await expect(sponsor).toBeVisible()
  await expect(sponsor).toHaveAttribute('href', 'https://afdian.com/a/Diceframe')
  await expect(sponsor).toHaveAttribute('target', '_blank')
  await expect(sponsor).toHaveAttribute('rel', /noopener/)
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1)
})

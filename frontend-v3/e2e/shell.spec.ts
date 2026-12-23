import { expect, test } from '@playwright/test'

const WELCOME: Record<string, string> = {
  'zh-CN': '欢迎回到游戏桌',
  en: 'Welcome back to the table',
}

test('login shell renders in the project locale', async ({ page }, testInfo) => {
  const locale = String(testInfo.project.use.locale)
  await page.addInitScript(() => {
    try {
      localStorage.clear()
    } catch { /* ignore */ }
  })
  await page.goto('/v3-preview/#/login')
  // First launch gates the app on a UI-language choice before the login shell.
  await expect(page.getByTestId('first-launch-language-confirm')).toBeVisible()
  await page.getByTestId('first-launch-language-confirm').click()
  await expect(page.locator('h1')).toHaveText(WELCOME[locale] || '')
  await expect(page.locator('input[type="password"]')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.lang)).toBe(locale)
  await page.waitForFunction(() => Array.from(document.images).every((img) => img.complete))
  await expect(page).toHaveScreenshot('login.png', { fullPage: false })
})

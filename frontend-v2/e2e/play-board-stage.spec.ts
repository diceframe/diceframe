import { expect, test } from './fixtures'
import { accessToken, PLAY_READY_TIMEOUT } from './support'

const GAME_KEY = 'web|e2e-room|web_bot'

const SCENE_DOCUMENT = {
  schema_version: 1,
  kind: 'scene',
  canonical_id: 'scene_stage_e2e',
  display_name: '舞台验收棋盘',
  navigation_name: '舞台验收棋盘',
  sort: 0,
  dimensions: { width: 1000, height: 700, padding: 0.1, offset_x: 0, offset_y: 0 },
  grid: { type: 'square', size: 100 },
  initial_view: { x: 500, y: 350, zoom: 0.6 },
  background: null,
  foreground: null,
  thumbnail: null,
  source_ref: null,
  external_ids: {},
  ownership: {},
  flags: {},
  extensions: {},
  provenance: {},
  placeables: { tokens: {}, walls: {}, lights: {}, notes: {} },
}

test('tactical board opens inside the play stage beside the story timeline', async ({ page }, info) => {
  const headers = { Authorization: `Bearer ${accessToken()}`, 'X-TRPG-Confirm': 'true' }
  const base = `/api/games/${encodeURIComponent(GAME_KEY)}/tactical-scenes`
  // desktop 与 mobile 共用同一份 e2e 数据：先查后建，避免 revision 冲突。
  const list = await page.request.get(base, { headers })
  const existing = (await list.json()) as { scenes?: { canonical_id: string }[]; revision?: number }
  if (!(existing.scenes || []).some(scene => scene.canonical_id === SCENE_DOCUMENT.canonical_id)) {
    const created = await page.request.post(base, {
      headers,
      data: { expected_revision: existing.revision ?? 0, scene: SCENE_DOCUMENT },
    })
    expect(created.ok()).toBe(true)
  }
  await page.goto(`/#/play?game=${encodeURIComponent(GAME_KEY)}`)
  await expect(page.getByTestId('timeline')).toBeVisible({ timeout: PLAY_READY_TIMEOUT })
  await page.getByTestId('play-scene-toggle').click()
  await page.getByTestId('scene-tab-tactical').click()
  await page.getByTestId('scene-panel-open-board').first().click()
  const stage = page.getByTestId('play-board-stage')
  await expect(stage).toBeVisible()
  await expect(stage.locator('.tactical-board-svg')).toBeVisible()
  await expect(page.getByTestId('timeline')).toBeVisible()
  await expect(page.locator('.composer')).toBeVisible()
  const geometry = await page.evaluate(() => {
    const board = document.querySelector('.play-board-area')!.getBoundingClientRect()
    const story = document.querySelector('.play-story-column')!.getBoundingClientRect()
    return { boardRight: board.right, boardBottom: board.bottom, storyLeft: story.left, storyTop: story.top, storyWidth: story.width, overflow: document.documentElement.scrollWidth - innerWidth }
  })
  if (info.project.name === 'desktop') expect(geometry.storyLeft).toBeGreaterThanOrEqual(geometry.boardRight - 1)
  else expect(geometry.storyTop).toBeGreaterThanOrEqual(geometry.boardBottom - 1)
  expect(geometry.storyWidth).toBeGreaterThan(150)
  expect(geometry.overflow).toBeLessThanOrEqual(1)
  await page.screenshot({ path: info.outputPath('board-in-stage.png') })
  await page.getByTestId('play-board-back').click()
  await expect(stage).toHaveCount(0)
  await expect(page.getByTestId('timeline')).toBeVisible()
})
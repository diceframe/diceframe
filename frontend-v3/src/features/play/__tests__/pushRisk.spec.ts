import { describe, expect, it, vi } from 'vitest'

const generateText = vi.hoisted(() => vi.fn())

vi.mock('@/api/endpoints', () => ({
  generationApi: { generateText },
}))

import { buildPushRiskRequest, suggestPushRisk } from '../pushRisk'

describe('pushRisk', () => {
  it('builds a concise Keeper prompt with the new approach and scene', () => {
    const req = buildPushRiskRequest({
      locale: 'zh-CN',
      skill: '图书馆使用',
      actorName: '艾琳',
      reason: '翻查旧报刊的夹缝',
      scene: '阿卡姆图书馆深夜',
    })
    expect(req.systemHint).toContain('Simplified Chinese')
    expect(req.prompt).toContain('图书馆使用')
    expect(req.prompt).toContain('翻查旧报刊的夹缝')
    expect(req.prompt).toContain('阿卡姆图书馆深夜')
    expect(req.language).toBe('zh-CN')
  })

  it('returns trimmed AI text and skips empty approaches', async () => {
    generateText.mockReset()
    generateText.mockResolvedValue({ ok: true, text: '  你触发了警铃，守卫正赶来。  ' })
    await expect(suggestPushRisk({ locale: 'zh-CN', skill: '潜行', reason: '撬开侧门' }))
      .resolves.toBe('你触发了警铃，守卫正赶来。')
    expect(generateText).toHaveBeenCalledTimes(1)
    await expect(suggestPushRisk({ locale: 'zh-CN', reason: '   ' })).resolves.toBe('')
    expect(generateText).toHaveBeenCalledTimes(1)
  })
})

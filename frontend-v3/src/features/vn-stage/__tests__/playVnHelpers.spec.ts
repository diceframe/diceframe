import { describe, expect, it } from 'vitest'
import type { LogEntry, StorySequence } from '@/api/types'
import { extractLatestVnRound, splitLongNarrationSegment } from '@/pages/play/playVnHelpers'

describe('splitLongNarrationSegment', () => {
  it('leaves short narration and dialogue segments untouched', () => {
    const shortNarration = {
      id: 'n1',
      kind: 'narration' as const,
      text: '酒馆里的壁炉噼啪作响，木门被寒风推开了一条缝隙。',
    }
    expect(splitLongNarrationSegment(shortNarration, 'fallback')).toEqual([shortNarration])

    const longDialogue = {
      id: 'd1',
      kind: 'dialogue' as const,
      speaker_id: 'elder',
      speaker_name: 'Elder',
      text: '这是一段很长的角色台词。'.repeat(20),
    }
    expect(splitLongNarrationSegment(longDialogue, 'fallback')).toEqual([longDialogue])
  })

  it('splits multi-paragraph narration on blank lines with deterministic IDs', () => {
    const result = splitLongNarrationSegment(
      {
        id: 'n2',
        kind: 'narration',
        text: '第一段描写港口的大雾。\n\n第二段描写远处的钟声。\n\n第三段描写石板路上的脚步。',
      },
      'fallback',
    )
    expect(result).toHaveLength(3)
    expect(result.map((s) => s.id)).toEqual(['n2-p0', 'n2-p1', 'n2-p2'])
    expect(result[0]?.text).toBe('第一段描写港口的大雾。')
    expect(result[2]?.text).toBe('第三段描写石板路上的脚步。')
  })

  it('splits long single-paragraph narration at sentence boundaries without tiny orphan chunks', () => {
    const sentence = '昏暗的油灯在石墙上投下摇曳的阴影，空气里弥漫着潮湿的苔藓气息。'
    const longText = `${sentence.repeat(5)}门后响起轻响。`
    const result = splitLongNarrationSegment({ id: '', kind: 'narration', text: longText }, 'r3-s0')
    expect(result.length).toBeGreaterThanOrEqual(2)
    expect(result[0]?.id).toBe('r3-s0-p0')
    for (const chunk of result) {
      expect(chunk.text.length).toBeGreaterThanOrEqual(30)
      expect(chunk.text.length).toBeLessThanOrEqual(175)
    }
    expect(result.map((c) => c.text).join('')).toBe(longText)
  })
})

describe('extractLatestVnRound', () => {
  it('chunks committed narration while keeping dialogue intact and avoiding mid-sentence live thrash', () => {
    const longSinglePara = '远方的山脊在雷鸣中被骤然照亮，雨水沿着破损的屋檐连成一片水幕。'.repeat(6)
    const log: LogEntry[] = [
      {
        round: 4,
        story: {
          version: 1,
          segments: [
            { id: 's0', kind: 'narration', text: longSinglePara },
            { id: 's1', kind: 'dialogue', speaker_id: 'npc1', speaker_name: '守门人', text: '你们来得太晚了。' },
          ],
        },
      },
    ]

    const singleParaLive: StorySequence = {
      version: 1,
      segments: [
        { id: 'ls0', kind: 'narration', text: longSinglePara },
      ],
    }

    const res1 = extractLatestVnRound(log, singleParaLive, 1)
    expect(res1.round).toBe(4)
    expect(res1.segments.length).toBeGreaterThan(2)
    expect(res1.segments[0]?.id).toBe('s0-p0')
    expect(res1.segments[res1.segments.length - 1]?.id).toBe('s1')
    expect(res1.liveSegments).toHaveLength(1)
    expect(res1.liveSegments?.[0]?.id).toBe('ls0')

    const multiParaLive: StorySequence = {
      version: 1,
      segments: [
        { id: 'ls0', kind: 'narration', text: '第一段已经结束。\n\n第二段仍在流式输出中。' },
      ],
    }
    const res2 = extractLatestVnRound(log, multiParaLive, 1)
    expect(res2.liveSegments).toHaveLength(2)
    expect(res2.liveSegments?.map((s) => s.id)).toEqual(['ls0-p0', 'ls0-p1'])
  })

  it('chunks plain gm_response fallback text when story segments are absent', () => {
    const log: LogEntry[] = [
      {
        round: 2,
        gm_response: '第一段场景叙述。\n\n第二段场景叙述。',
      },
    ]
    const res = extractLatestVnRound(log, null, 1)
    expect(res.segments.map((s) => s.id)).toEqual(['r2-narration-p0', 'r2-narration-p1'])
  })
})

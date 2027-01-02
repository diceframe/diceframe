import type { LogEntry, StorySegment, StorySequence } from '@/api/types'
import type { VnStorySegmentInput } from '@/features/vn-stage'
import { stripNarrativeTags } from '@/lib/ruleDisplay'

function pickActiveStory(entry: LogEntry | undefined): StorySequence | null {
  if (!entry) return null
  const idx = typeof entry.current_swipe === 'number' ? entry.current_swipe : -1
  if (idx >= 0 && Array.isArray(entry.swipes) && entry.swipes[idx] && typeof entry.swipes[idx] === 'object') {
    const sw = entry.swipes[idx] as { story?: StorySequence }
    if (sw.story && Array.isArray(sw.story.segments) && sw.story.segments.length) return sw.story
  }
  if (entry.story && Array.isArray(entry.story.segments) && entry.story.segments.length) return entry.story
  return null
}

function pickActiveResponseText(entry: LogEntry | undefined): string {
  if (!entry) return ''
  const idx = typeof entry.current_swipe === 'number' ? entry.current_swipe : -1
  if (idx >= 0 && Array.isArray(entry.swipes) && entry.swipes[idx] !== undefined) {
    const sw = entry.swipes[idx]
    if (typeof sw === 'string') return sw
    if (sw && typeof sw === 'object') {
      const rec = sw as { gm_response?: string; text?: string }
      if (rec.gm_response || rec.text) return String(rec.gm_response || rec.text || '')
    }
  }
  return String(entry.gm_response || '')
}

function mapSegment(seg: StorySegment, fallbackId: string): VnStorySegmentInput {
  return {
    id: seg.id || fallbackId,
    kind: seg.kind === 'dialogue' ? 'dialogue' : 'narration',
    text: seg.text || '',
    speaker_id: seg.speaker_id,
    speaker_name: seg.speaker_name,
    emotion: seg.emotion,
    portrait: seg.portrait ?? null,
  }
}

const NARRATION_CHUNK_MAX_CHARS = 140
const NARRATION_TINY_TAIL_CHARS = 30
const NARRATION_TAIL_MERGE_LIMIT = NARRATION_CHUNK_MAX_CHARS + 35

function splitParagraphBySentences(paragraph: string): string[] {
  if (paragraph.length <= NARRATION_CHUNK_MAX_CHARS) return [paragraph]
  const parts = paragraph.split(/(?<=[。！？!?\n])/).filter((part) => part.length > 0)
  if (parts.length <= 1) return [paragraph]

  const chunks: string[] = []
  let buffer = ''
  for (const part of parts) {
    const trimmedBuf = buffer.trim()
    const candidate = (buffer + part).trim()
    if (trimmedBuf && candidate.length > NARRATION_CHUNK_MAX_CHARS) {
      chunks.push(trimmedBuf)
      buffer = part.trimStart()
    } else {
      buffer += part
    }
  }

  const tail = buffer.trim()
  if (tail) {
    if (
      chunks.length > 0
      && tail.length < NARRATION_TINY_TAIL_CHARS
      && chunks[chunks.length - 1]!.length + tail.length <= NARRATION_TAIL_MERGE_LIMIT
    ) {
      const prev = chunks[chunks.length - 1]!
      const sep = /[A-Za-z0-9]$/.test(prev) && /^[A-Za-z0-9]/.test(tail) ? ' ' : ''
      chunks[chunks.length - 1] = `${prev}${sep}${tail}`
    } else {
      chunks.push(tail)
    }
  }

  return chunks.length ? chunks : [paragraph]
}

function splitNarrationParagraphsOnly(seg: VnStorySegmentInput, fallbackId: string): VnStorySegmentInput[] {
  const baseId = seg.id || fallbackId
  if (seg.kind !== 'narration') return [{ ...seg, id: baseId }]
  const trimmed = (seg.text || '').trim()
  if (!trimmed || !/\n{2,}/.test(trimmed)) return [{ ...seg, id: baseId }]
  const paragraphs = trimmed.split(/\n{2,}/).map((p) => p.trim()).filter(Boolean)
  if (paragraphs.length <= 1) return [{ ...seg, id: baseId }]
  return paragraphs.map((text, idx) => ({
    ...seg,
    id: `${baseId}-p${idx}`,
    text,
  }))
}

export function splitLongNarrationSegment(
  seg: VnStorySegmentInput,
  fallbackId: string,
): VnStorySegmentInput[] {
  const baseId = seg.id || fallbackId
  if (seg.kind !== 'narration') return [{ ...seg, id: baseId }]

  const trimmed = (seg.text || '').trim()
  const hasBlankLines = /\n{2,}/.test(trimmed)
  if (!trimmed || (trimmed.length <= NARRATION_CHUNK_MAX_CHARS && !hasBlankLines)) {
    return [{ ...seg, id: baseId }]
  }

  const paragraphs = trimmed.split(/\n{2,}/).map((p) => p.trim()).filter(Boolean)
  const chunks: string[] = []
  for (const para of paragraphs) {
    chunks.push(...splitParagraphBySentences(para))
  }

  if (chunks.length <= 1) {
    return [{ ...seg, id: baseId, text: chunks[0] ?? trimmed }]
  }

  return chunks.map((text, idx) => ({
    ...seg,
    id: `${baseId}-p${idx}`,
    text,
  }))
}

export function extractLatestVnRound(
  gameLog: LogEntry[],
  liveStory: StorySequence | null,
  fallbackRound = 1,
): { round: number; segments: VnStorySegmentInput[]; liveSegments: VnStorySegmentInput[] | null } {
  const latest = gameLog.length ? gameLog[gameLog.length - 1] : undefined
  const round = Number(latest?.round ?? fallbackRound) || 1
  const story = pickActiveStory(latest)

  let segments: VnStorySegmentInput[] = []
  if (story && story.segments.length) {
    segments = story.segments.flatMap((seg, idx) => {
      const fallbackId = `r${round}-s${idx}`
      return splitLongNarrationSegment(mapSegment(seg, fallbackId), fallbackId)
    })
  } else if (latest) {
    const cleaned = stripNarrativeTags(pickActiveResponseText(latest)).trim()
    if (cleaned) {
      const fallbackId = `r${round}-narration`
      segments = splitLongNarrationSegment({
        id: fallbackId,
        kind: 'narration',
        text: cleaned,
      }, fallbackId)
    }
  }

  const liveSegments = liveStory && Array.isArray(liveStory.segments) && liveStory.segments.length
    ? liveStory.segments.flatMap((seg, idx) => {
        const fallbackId = `live-r${round}-s${idx}`
        return splitNarrationParagraphsOnly(mapSegment(seg, fallbackId), fallbackId)
      })
    : null

  return { round, segments, liveSegments }
}

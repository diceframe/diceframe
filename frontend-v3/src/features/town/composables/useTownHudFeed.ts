import { computed, ref } from 'vue'
import { useTownStore } from '../store'
import { formatTownLocation } from './townHudHelpers'

export type TrpgFeedTab = 'all' | 'drama' | 'checks'

interface TrpgFeedTurnLine {
  id: string
  speakerId: string
  speakerName: string
  listenerName: string
  speechText: string
  thoughtText: string
}

interface TrpgFeedItem {
  id: string
  kind: 'drama' | 'check'
  day: number
  timeLabel: string
  speakerId?: string
  speakerName: string
  partnerName?: string
  locationLabel?: string
  causeLabel?: string
  beatText?: string
  effectText?: string
  actionText?: string
  speechText: string
  thoughtText?: string
  turns?: TrpgFeedTurnLine[]
  badgeText?: string
  badgeTone?: 'good' | 'bad' | 'neutral'
}

export function useTownHudFeed() {
  const store = useTownStore()
  const trpgFeedTab = ref<TrpgFeedTab>('all')

  const items = computed<TrpgFeedItem[]>(() => {
    const town = store.activeTown
    if (!town) return []
    const npcNameById = new Map<string, string>(town.npcs.map((n) => [n.id, n.name]))
    const list: TrpgFeedItem[] = []

    // liveEvents is stored newest-first (index 0 is latest)
    const events = (town.liveEvents ?? []).slice(0, 20)
    for (const ev of events) {
      const locText = formatTownLocation(town, ev.locationId || '', store.copy.v2.regionNames)
      const rawTurns = ev.turns ?? []
      if (rawTurns.length === 0) continue

      const turnLines: TrpgFeedTurnLine[] = rawTurns.map((t, ti) => {
        const fallbackPartnerId = t.speakerId === ev.speakerAId ? ev.speakerBId : ev.speakerAId
        const resolvedListener =
          t.listenerName ||
          (t.listenerId ? npcNameById.get(t.listenerId) : '') ||
          npcNameById.get(fallbackPartnerId) ||
          ''
        return {
          id: `${ev.id}-t${ti}`,
          speakerId: t.speakerId,
          speakerName: t.speakerName || npcNameById.get(t.speakerId) || '',
          listenerName:
            resolvedListener && resolvedListener !== t.speakerName ? resolvedListener : '',
          speechText: t.speech || '',
          thoughtText: t.innerThought || '',
        }
      })

      const causeKey = ev.triggerCause || ''
      const rawCause = (ev.topicCause || '').trim()
      const causeLabel =
        rawCause && !store.copy.v4.triggerCauseLabels[rawCause]
          ? rawCause
          : store.copy.v4.triggerCauseLabels[causeKey || rawCause] || ''

      const effectText = ev.worldEffect ? store.copy.v4.formatWorldEffect(ev.worldEffect) : ''
      const beatText = ev.scenarioBeat ? store.copy.v4.formatScenarioBeat(ev.scenarioBeat) : ''
      const firstTurn = turnLines[0]

      list.push({
        id: ev.id,
        kind: 'drama',
        day: Number(ev.day || town.day || 1),
        timeLabel: ev.timeText || '',
        speakerId: firstTurn.speakerId,
        speakerName: firstTurn.speakerName,
        partnerName: firstTurn.listenerName,
        locationLabel: locText,
        causeLabel,
        beatText,
        effectText,
        actionText: ev.hearsay || '',
        speechText: firstTurn.speechText,
        thoughtText: firstTurn.thoughtText,
        turns: turnLines,
        badgeText: ev.clueTitle || '',
        badgeTone: ev.clueTitle ? 'good' : 'neutral',
      })
    }

    // checkLog is also stored newest-first (index 0 is latest)
    const checks = (town.checkLog ?? []).slice(0, 12)
    for (const ck of checks) {
      const isOk = ck.outcome === 'success' || ck.outcome === 'crit_success'
      list.push({
        id: `ck-${ck.id}`,
        kind: 'check',
        day: Number(ck.day || town.day || 1),
        timeLabel: `D${ck.day}`,
        speakerName: ck.targetName || ck.skill,
        speechText: ck.approach || ck.skill,
        thoughtText: ck.unlockedClue ? ck.unlockedClue.clueKey : '',
        badgeText: `d${ck.dieSides}=${ck.roll} (${ck.total}/${ck.dc})`,
        badgeTone: isOk ? 'good' : 'bad',
      })
    }
    if (trpgFeedTab.value === 'drama') return list.filter((it) => it.kind === 'drama')
    if (trpgFeedTab.value === 'checks') return list.filter((it) => it.kind === 'check')
    return list
  })

  const trpgFeedGrouped = computed(() => {
    const list = items.value
    let lastDay = -1
    return list.map((item) => {
      const showDayHeader = item.day !== lastDay
      lastDay = item.day
      return { item, showDayHeader }
    })
  })

  return { trpgFeedTab, trpgFeedGrouped }
}

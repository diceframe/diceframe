import { expect, it } from 'vitest'
import { effectiveUiLocale, reviewedCatalog, sourceFingerprint } from './policy'
import { normalizeLocale } from './index'

it('keeps the locale identity for content while paused UI falls back to English', () => {
  const policy = { ja: { status: 'paused' }, de: { status: 'active' } }
  expect(normalizeLocale('ja-JP')).toBe('ja')
  expect(effectiveUiLocale('ja', policy)).toBe('en')
  expect(effectiveUiLocale('de', policy)).toBe('de')
})

it('keeps reviewed entries and falls back for stale, blank or missing entries', () => {
  const english = { label: 'Current', blank: 'Fallback', missing: 'Missing', nested: { key: 'New text' } }
  const translated = { label: '日本語', blank: ' ', nested: { key: '旧訳' } }
  const baseline = {
    label: sourceFingerprint('Current'),
    blank: sourceFingerprint('Fallback'),
    'nested.key': sourceFingerprint('Old text'),
  }
  expect(reviewedCatalog(english, translated, baseline)).toEqual({ label: '日本語' })
  expect(reviewedCatalog(english, translated, {
    ...baseline, 'nested.key': sourceFingerprint(english.nested.key),
  })).toEqual({ label: '日本語', nested: { key: '旧訳' } })
})

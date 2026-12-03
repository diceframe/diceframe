import { describe, expect, it } from 'vitest'
import { createThemeOverrides } from '../src/styles/theme'

const PALETTE = {
  fontBody: 'system-ui, sans-serif',
  canvas: '#0d1520',
  surface1: '#121c26',
  surface2: '#182532',
  surface3: '#223447',
  surfaceRaised: '#2d4251',
  control: '#0b141e',
  border: '#806b46',
  borderSoft: 'rgba(210, 178, 112, .24)',
  accent: '#c7a362',
  accentStrong: '#f0d8a0',
  interactive: '#4d9bc9',
  interactiveStrong: '#89cbed',
  success: '#4f9c7d',
  warning: '#d39b4d',
  danger: '#a95750',
  info: '#7395a0',
  text: '#f0eee5',
  textSecondary: '#d0d3c9',
  textMuted: '#929d98',
  onAccent: '#17140e',
  hover: 'rgba(77, 155, 201, .13)',
  focus: 'rgba(91, 171, 220, .44)',
  radiusSmall: '6px',
  radius: '8px',
}

function strings(value: unknown, out: string[] = []): string[] {
  if (typeof value === 'string') out.push(value)
  else if (value && typeof value === 'object') {
    for (const child of Object.values(value)) strings(child, out)
  }
  return out
}

describe('naive theme overrides', () => {
  it('never passes color-mix() expressions to the seemly color parser', () => {
    const overrides = createThemeOverrides(PALETTE)

    expect(strings(overrides).filter(value => value.includes('color-mix('))).toEqual([])
  })

  it('resolves mixes into legacy color syntax and keeps a concrete fallback', () => {
    const overrides = createThemeOverrides(PALETTE)
    const button = overrides.Button as Record<string, string>

    // The probe may resolve to color(srgb …); Naive must still receive rgb().
    expect(button.colorPrimary).toMatch(/^rgb\(/)
    expect(button.colorError).toMatch(/^rgb\(/)
    expect(button.borderDisabledPrimary).toMatch(/^1px solid rgba?\(/)
    expect(button.textColorDisabledPrimary).toMatch(/^rgba?\(/)
  })
})
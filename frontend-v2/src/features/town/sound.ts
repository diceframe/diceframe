/** Lightweight procedural Web Audio SFX for tactile indie-game feedback (zero external assets). */

class TownSoundEngine {
  private ctx: AudioContext | null = null
  public enabled = true

  private ensureContext(): AudioContext | null {
    if (!this.enabled || typeof window === 'undefined') return null
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
      if (!AudioCtx) return null
      this.ctx = new AudioCtx()
    }
    if (this.ctx.state === 'suspended') {
      void this.ctx.resume()
    }
    return this.ctx
  }

  private playTone(
    freqStart: number,
    freqEnd: number,
    durationSec: number,
    type: OscillatorType,
    gainPeak = 0.12,
    delaySec = 0,
  ) {
    const ctx = this.ensureContext()
    if (!ctx) return
    const now = ctx.currentTime + delaySec
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.type = type
    osc.frequency.setValueAtTime(freqStart, now)
    osc.frequency.exponentialRampToValueAtTime(Math.max(40, freqEnd), now + durationSec)
    gain.gain.setValueAtTime(0.0001, now)
    gain.gain.linearRampToValueAtTime(gainPeak, now + 0.012)
    gain.gain.exponentialRampToValueAtTime(0.0001, now + durationSec)
    osc.connect(gain)
    gain.connect(ctx.destination)
    osc.start(now)
    osc.stop(now + durationSec + 0.02)
  }

  public click() {
    this.playTone(540, 320, 0.06, 'triangle', 0.08)
  }

  public pageFlip() {
    this.playTone(300, 620, 0.09, 'sine', 0.07)
  }

  public till() {
    this.playTone(170, 75, 0.11, 'square', 0.07)
  }

  public water() {
    this.playTone(420, 760, 0.08, 'sine', 0.07)
    this.playTone(580, 920, 0.09, 'sine', 0.05, 0.05)
  }

  public harvest() {
    this.playTone(520, 780, 0.09, 'triangle', 0.1)
    this.playTone(780, 1040, 0.12, 'triangle', 0.09, 0.07)
  }

  public coin() {
    this.playTone(988, 1318, 0.08, 'sine', 0.1)
    this.playTone(1318, 1760, 0.16, 'sine', 0.09, 0.07)
  }

  public place() {
    this.playTone(220, 140, 0.09, 'triangle', 0.1)
    this.playTone(330, 260, 0.06, 'triangle', 0.06, 0.04)
  }

  public sealContract() {
    this.playTone(440, 440, 0.1, 'triangle', 0.09)
    this.playTone(554, 554, 0.1, 'triangle', 0.09, 0.09)
    this.playTone(659, 880, 0.22, 'triangle', 0.11, 0.18)
  }

  public step() {
    this.playTone(145, 95, 0.04, 'triangle', 0.035)
  }
}

export const townSound = new TownSoundEngine()

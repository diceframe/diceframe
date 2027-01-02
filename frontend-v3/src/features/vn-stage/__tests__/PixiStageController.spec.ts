import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Live2DActorRenderer, registerLive2DRuntime } from '../engine/Live2DActorRenderer'
import { resetPixiLoaderForTest, setPixiLoaderForTest } from '../engine/loadPixi'
import { PixiStageController } from '../engine/PixiStageController'
import { StageAssetPool } from '../engine/StageAssetPool'
import { StaticPortraitRenderer } from '../engine/StaticPortraitRenderer'
import {
  assignStageSlots,
  type Live2DRuntimeAdapter,
  type StageDisplayObjectLike,
  type StagePixiModule,
  type StageTextureLike,
  type StageTickerLike,
} from '../engine/types'

function createPoint(x = 0, y = 0) {
  return {
    x,
    y,
    set(nx: number, ny?: number) {
      this.x = nx
      this.y = ny ?? nx
    },
  }
}

function createMockTexture(url: string, width = 800, height = 1200): StageTextureLike & { url: string } {
  return {
    url,
    width,
    height,
    destroyed: false,
    destroy() {
      this.destroyed = true
    },
  }
}

function createMockContainer() {
  const children: StageDisplayObjectLike[] = []
  return {
    x: 0,
    y: 0,
    alpha: 1,
    rotation: 0,
    zIndex: 0,
    visible: true,
    label: '',
    scale: createPoint(1, 1),
    filters: null as unknown[] | null,
    sortableChildren: false,
    children,
    addChild<T extends StageDisplayObjectLike>(...items: T[]): T {
      for (const item of items) {
        children.push(item)
      }
      return items[0]!
    },
    removeChild<T extends StageDisplayObjectLike>(item: T): T {
      const idx = children.indexOf(item)
      if (idx >= 0) children.splice(idx, 1)
      return item
    },
    removeFromParent() {},
    destroy() {
      children.length = 0
    },
  }
}

function createMockPixi(loadImpl?: (url: string) => Promise<StageTextureLike>) {
  const tickerListeners = new Set<(ticker: StageTickerLike) => void>()
  const appDestroySpy = vi.fn()
  const renderSpy = vi.fn()
  const resizeSpy = vi.fn()
  const unloadSpy = vi.fn(async () => {})
  const initOptions: Record<string, unknown>[] = []

  const ticker: StageTickerLike = {
    deltaMS: 16.67,
    started: false,
    add(fn) {
      tickerListeners.add(fn)
    },
    remove(fn) {
      tickerListeners.delete(fn)
    },
    start() {
      this.started = true
    },
    stop() {
      this.started = false
    },
  }

  function stepTicker(ms = 16.67) {
    ticker.deltaMS = ms
    for (const fn of [...tickerListeners]) {
      fn(ticker)
    }
  }

  class MockContainer {
    x = 0
    y = 0
    alpha = 1
    rotation = 0
    zIndex = 0
    visible = true
    label = ''
    scale = createPoint(1, 1)
    filters: unknown[] | null = null
    sortableChildren = false
    children: StageDisplayObjectLike[] = []
    addChild<T extends StageDisplayObjectLike>(...items: T[]): T {
      for (const item of items) {
        this.children.push(item)
      }
      return items[0]!
    }
    removeChild<T extends StageDisplayObjectLike>(item: T): T {
      const idx = this.children.indexOf(item)
      if (idx >= 0) this.children.splice(idx, 1)
      return item
    }
    removeFromParent() {}
    destroy() {
      this.children.length = 0
    }
  }

  class MockSprite extends MockContainer {
    texture: StageTextureLike
    anchor = createPoint(0, 0)
    width = 100
    height = 100
    constructor(texture?: StageTextureLike) {
      super()
      this.texture = texture ?? createMockTexture('empty', 1, 1)
    }
  }

  class MockGraphics extends MockContainer {
    clear() { return this }
    rect() { return this }
    roundRect() { return this }
    circle() { return this }
    ellipse() { return this }
    moveTo() { return this }
    lineTo() { return this }
    fill() { return this }
    stroke() { return this }
  }

  class MockText extends MockContainer {
    text: string
    anchor = createPoint(0, 0)
    style: unknown
    constructor(opts: { text: string; style?: Record<string, unknown> }) {
      super()
      this.text = opts.text
      this.style = opts.style
    }
  }

  class MockColorMatrixFilter {
    brightnessValues: number[] = []
    brightness(value: number) {
      this.brightnessValues.push(value)
    }
    reset() {}
  }

  class MockApplication {
    canvas = document.createElement('canvas')
    stage = new MockContainer()
    ticker = ticker
    renderer = { resize: resizeSpy, render: renderSpy }
    async init(opts: Record<string, unknown>) {
      initOptions.push(opts)
    }
    render = renderSpy
    destroy = appDestroySpy
  }

  const pixi: StagePixiModule = {
    Application: MockApplication,
    Container: MockContainer,
    Sprite: MockSprite,
    Graphics: MockGraphics,
    Text: MockText,
    ColorMatrixFilter: MockColorMatrixFilter,
    Assets: {
      load: loadImpl ?? (async (url) => createMockTexture(url)),
      unload: unloadSpy,
    },
    Texture: {
      EMPTY: createMockTexture('empty', 1, 1),
    },
  }

  return {
    pixi,
    ticker,
    tickerListeners,
    initOptions,
    appDestroySpy,
    renderSpy,
    unloadSpy,
    stepTicker,
  }
}

describe('PixiStageController & renderers', () => {
  beforeEach(() => {
    registerLive2DRuntime(null)
  })

  afterEach(() => {
    resetPixiLoaderForTest()
    registerLive2DRuntime(null)
  })

  it('assigns adaptive 7-slot layouts cleanly', () => {
    expect(assignStageSlots(0)).toEqual([])
    expect(assignStageSlots(1)).toEqual(['center'])
    expect(assignStageSlots(2)).toEqual(['left13', 'right13'])
    expect(assignStageSlots(3)).toEqual(['left', 'center', 'right'])
    expect(assignStageSlots(4)).toEqual(['left14', 'left13', 'right13', 'right14'])
    expect(assignStageSlots(7)).toHaveLength(7)
  })

  it('builds the 5-layer scene tree and defaults to on-demand rendering (autoStart: false)', async () => {
    const mock = createMockPixi()
    setPixiLoaderForTest(async () => mock.pixi)

    const host = document.createElement('div')
    Object.defineProperty(host, 'clientWidth', { value: 1280 })
    Object.defineProperty(host, 'clientHeight', { value: 720 })

    const controller = new PixiStageController()
    await controller.init(host)

    expect(mock.initOptions[0]?.autoStart).toBe(false)
    expect(controller.isTicking).toBe(false)
    expect(mock.ticker.started).toBe(false)

    const root = controller.layers?.rootContainer
    expect(root?.children.map((c) => c.label)).toEqual([
      'backgroundLayer',
      'ambientBackLayer',
      'actorLayer',
      'lightingOverlayLayer',
      'foregroundFxLayer',
    ])

    // Turning on rain starts the ticker; switching back to none stops it.
    controller.setAmbient('rain')
    expect(controller.isTicking).toBe(true)
    expect(mock.ticker.started).toBe(true)

    controller.setAmbient('none')
    expect(controller.isTicking).toBe(false)
    expect(mock.ticker.started).toBe(false)

    controller.destroy()
    expect(mock.appDestroySpy).toHaveBeenCalledTimes(1)
    expect(mock.tickerListeners.size).toBe(0)
  })

  it('discards stale async texture responses in StaticPortraitRenderer using requestId', async () => {
    const resolvers = new Map<string, (tex: StageTextureLike) => void>()
    const mock = createMockPixi(
      (url) =>
        new Promise<StageTextureLike>((resolve) => {
          resolvers.set(url, resolve)
        }),
    )
    const pool = new StageAssetPool(mock.pixi)
    const renderer = new StaticPortraitRenderer(mock.pixi, pool)
    const parent = createMockContainer()

    const mountPromise = renderer.mount(
      parent,
      {
        actorId: 'hero',
        displayName: 'Hero',
        modelKind: 'standing_portrait',
        baseUrl: '/base.webp',
        expressions: { happy: '/happy.webp', sad: '/sad.webp' },
        emotion: 'happy',
        slot: 'center',
        isSpeaking: true,
      },
      { width: 1280, height: 720, scale: 1 },
    )

    // Supersede slow 'happy' load with faster 'sad' load.
    const updatePromise = renderer.update(
      {
        actorId: 'hero',
        displayName: 'Hero',
        modelKind: 'standing_portrait',
        baseUrl: '/base.webp',
        expressions: { happy: '/happy.webp', sad: '/sad.webp' },
        emotion: 'sad',
        slot: 'center',
        isSpeaking: true,
      },
      2,
    )

    resolvers.get('/sad.webp')?.(createMockTexture('/sad.webp'))
    await updatePromise

    // Now the stale 'happy' response arrives; it must be discarded and released.
    resolvers.get('/happy.webp')?.(createMockTexture('/happy.webp'))
    await mountPromise

    expect(pool.getRefCount('/sad.webp')).toBe(1)
    expect(pool.getRefCount('/happy.webp')).toBe(0)

    renderer.unmount()
    expect(pool.getRefCount('/sad.webp')).toBe(0)
  })

  it('gracefully degrades Live2DActorRenderer when runtime is absent and enforces policy when present', async () => {
    const mock = createMockPixi()
    const pool = new StageAssetPool(mock.pixi)
    const parent = createMockContainer()

    // Case 1: no Live2D runtime installed -> degrades cleanly to standing_portrait.
    const degraded = new Live2DActorRenderer(mock.pixi, pool)
    await degraded.mount(
      parent,
      {
        actorId: 'l1',
        displayName: 'Mira',
        modelKind: 'live2d',
        baseUrl: '/models/mira.model3.json',
        fallbackPortraitUrl: '/mira.webp',
        emotion: 'happy',
        slot: 'center',
        isSpeaking: true,
      },
      { width: 1280, height: 720, scale: 1 },
    )
    expect(degraded.isDegraded).toBe(true)
    degraded.unmount()

    // Case 2: runtime installed -> obeys disabledExpressions / disabledMotions & lip-sync.
    const setExpression = vi.fn()
    const playMotion = vi.fn()
    const setLipSync = vi.fn()
    const destroyModel = vi.fn()
    const runtime: Live2DRuntimeAdapter = {
      async loadModel() {
        return {
          displayObject: createMockContainer(),
          setExpression,
          playMotion,
          setLipSync,
          destroy: destroyModel,
        }
      },
    }
    registerLive2DRuntime(runtime)

    const live = new Live2DActorRenderer(mock.pixi, pool)
    await live.mount(
      parent,
      {
        actorId: 'l2',
        displayName: 'Mira',
        modelKind: 'live2d',
        baseUrl: '/models/mira.model3.json',
        emotion: 'angry',
        slot: 'right13',
        isSpeaking: true,
        live2dControls: { disabledExpressions: ['angry'], disabledMotions: ['angry'] },
      },
      { width: 1280, height: 720, scale: 1 },
    )
    expect(live.isDegraded).toBe(false)
    expect(setExpression).not.toHaveBeenCalled()
    expect(playMotion).not.toHaveBeenCalled()

    live.triggerEmotionFx('happy')
    expect(setExpression).toHaveBeenCalledWith('happy')
    expect(playMotion).toHaveBeenCalledWith('happy')

    live.setLipSyncAmplitude(1.5)
    expect(setLipSync).toHaveBeenCalledWith(1)

    live.unmount()
    expect(destroyModel).toHaveBeenCalledTimes(1)
  })

  it('animates speaking portraits with breathing, emotion FX badge, medium-shot scale, and stage vignette', async () => {
    const mock = createMockPixi()
    setPixiLoaderForTest(async () => mock.pixi)
    const host = document.createElement('div')
    Object.defineProperty(host, 'clientWidth', { value: 1280 })
    Object.defineProperty(host, 'clientHeight', { value: 720 })

    const controller = new PixiStageController()
    await controller.init(host)

    await controller.syncActors([
      {
        actorId: 'sakura',
        displayName: 'Sakura',
        modelKind: 'standing_portrait',
        baseUrl: '/sakura.webp',
        emotion: 'happy',
        slot: 'center',
        isSpeaking: true,
      },
    ])
    expect(controller.actorCount).toBe(1)
    expect(controller.isTicking).toBe(true)

    const actorLayer = controller.layers?.actorLayer
    const actorRoot = actorLayer?.children[0] as StageDisplayObjectLike & { children: StageDisplayObjectLike[] }
    const sprite = actorRoot.children[0]!
    const badge = actorRoot.children[1]!
    // Full-body 800x1200 sprite zooms into classic Galgame half-body framing (bottom extends below viewport).
    expect(sprite.scale.y).toBeGreaterThan(0.95)
    expect(actorRoot.y).toBeGreaterThan(720)

    // Full-body sweep pans smoothly from shoes/hem up to half-body framing.
    const restY = actorRoot.y
    controller.triggerFullBodySweep('sakura')
    mock.stepTicker(50)
    expect(actorRoot.y).toBeLessThan(restY)
    for (let i = 0; i < 30; i += 1) {
      mock.stepTicker(100)
    }
    expect(Math.abs(actorRoot.y - restY)).toBeLessThan(5)

    // Breathing keeps ticking active even when emotion is idle.
    const yBefore = actorRoot.y
    mock.stepTicker(200)
    expect(actorRoot.y).not.toBe(yBefore)

    // Emotion badge appears for happy and auto-hides after 1.4s.
    controller.triggerEmotion('sakura', 'happy')
    expect(badge.visible).toBe(true)
    mock.stepTicker(100)
    expect(badge.alpha).toBeGreaterThan(0)
    for (let i = 0; i < 20; i += 1) {
      mock.stepTicker(100)
    }
    expect(badge.visible).toBe(false)

    // Clearing actors removes them cleanly and turns off vignette.
    await controller.syncActors([])
    expect(controller.actorCount).toBe(0)
    controller.destroy()
  })
})

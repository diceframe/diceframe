import type { StagePixiModule } from './types'

type PixiLoader = () => Promise<StagePixiModule>

const defaultLoader: PixiLoader = async () => {
  const mod = await import('pixi.js')
  return mod as unknown as StagePixiModule
}

let activeLoader: PixiLoader = defaultLoader
let cachedPromise: Promise<StagePixiModule> | null = null

/**
 * Dynamically imports PixiJS v8 on first use so users who never open the stage
 * incur zero bundle cost on initial page load.
 */
export function loadPixi(): Promise<StagePixiModule> {
  if (!cachedPromise) {
    cachedPromise = activeLoader().catch((err) => {
      cachedPromise = null
      throw err
    })
  }
  return cachedPromise
}

export function setPixiLoaderForTest(loader: PixiLoader | null): void {
  activeLoader = loader ?? defaultLoader
  cachedPromise = null
}

export function resetPixiLoaderForTest(): void {
  activeLoader = defaultLoader
  cachedPromise = null
}

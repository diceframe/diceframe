/**
 * HD-2D Dynamic Daylight, Shadows, Night Lantern Glow & Weather Particle Rig.
 *
 * Clean-room original Three.js lighting system:
 * - Drives sun/moon DirectionalLight angle, shadow intensity, Hemisphere fill, and sky/fog color
 *   continuously from `minutesOfDay` (0..1440).
 * - Automatically warms up building windows, porch lanterns, streetlamps, and night fireflies
 *   as twilight & night fall.
 * - Renders crisp 3D rain streaks when `weather === 'rainy'`.
 */

import * as THREE from 'three'
import type { ThemeSkinDef } from './registry'
import type { BuiltHd2dBuilding } from './buildingBuilder'

export interface Hd2dLightingRig {
  update: (
    minutesOfDay: number,
    isRainy: boolean,
    dt: number,
    elapsedSec: number,
    buildings: BuiltHd2dBuilding[],
    lampLights: THREE.PointLight[],
    lampEmissiveMats: THREE.MeshStandardMaterial[],
  ) => void
  dispose: () => void
}

function lerpColor(a: THREE.Color, b: THREE.Color, t: number, out: THREE.Color): THREE.Color {
  return out.copy(a).lerp(b, Math.max(0, Math.min(1, t)))
}

export function createHd2dLightingRig(
  scene: THREE.Scene,
  skin: ThemeSkinDef,
  worldW: number,
  worldH: number,
): Hd2dLightingRig {
  const pal = skin.palette
  const cx = worldW / 2
  const cz = worldH / 2

  const skyDay = new THREE.Color(pal.skyDay)
  const skyDusk = new THREE.Color(pal.skyDusk)
  const skyNight = new THREE.Color(pal.skyNight)
  const fogDay = new THREE.Color(pal.fogDay)
  const fogDusk = new THREE.Color(pal.fogDusk)
  const fogNight = new THREE.Color(pal.fogNight)
  const rainTint = new THREE.Color('#667788')

  const sunColorDay = new THREE.Color('#fff5e0')
  const sunColorDusk = new THREE.Color('#ff9d57')
  const moonColorNight = new THREE.Color('#6f96d6')

  const hemiSkyDay = new THREE.Color('#e6f2ff')
  const hemiGroundDay = new THREE.Color('#5a5142')
  const hemiSkyNight = new THREE.Color('#22355c')
  const hemiGroundNight = new THREE.Color('#131926')

  const tmpSky = new THREE.Color()
  const tmpFog = new THREE.Color()
  const tmpSun = new THREE.Color()
  const tmpHemiSky = new THREE.Color()
  const tmpHemiGnd = new THREE.Color()

  // Hemisphere ambient fill
  const hemi = new THREE.HemisphereLight(hemiSkyDay, hemiGroundDay, 0.72)
  scene.add(hemi)

  // Primary shadow-casting DirectionalLight (Sun by day, Moon by night)
  const dirLight = new THREE.DirectionalLight(sunColorDay, 1.45)
  dirLight.position.set(cx + 18, 28, cz + 14)
  dirLight.target.position.set(cx, 0, cz)
  dirLight.castShadow = true
  dirLight.shadow.mapSize.set(2048, 2048)
  dirLight.shadow.camera.near = 2
  dirLight.shadow.camera.far = 88
  const halfExtent = Math.max(worldW, worldH) * 0.62
  dirLight.shadow.camera.left = -halfExtent
  dirLight.shadow.camera.right = halfExtent
  dirLight.shadow.camera.top = halfExtent
  dirLight.shadow.camera.bottom = -halfExtent
  dirLight.shadow.bias = -0.0005
  scene.add(dirLight)
  scene.add(dirLight.target)

  const fog = new THREE.Fog(fogDay.getHex(), 32, 94)
  scene.fog = fog
  scene.background = skyDay.clone()

  // 3D Rain streaks buffer (visible only when rainy)
  const rainCount = 320
  const rainPositions = new Float32Array(rainCount * 6)
  const rainSeeds = new Float32Array(rainCount * 3)
  for (let i = 0; i < rainCount; i++) {
    rainSeeds[i * 3] = Math.random() * worldW
    rainSeeds[i * 3 + 1] = Math.random() * 18
    rainSeeds[i * 3 + 2] = Math.random() * worldH
  }
  const rainGeo = new THREE.BufferGeometry()
  rainGeo.setAttribute('position', new THREE.BufferAttribute(rainPositions, 3))
  const rainMat = new THREE.LineBasicMaterial({
    color: '#c8e4ff',
    transparent: true,
    opacity: 0.42,
  })
  const rainLines = new THREE.LineSegments(rainGeo, rainMat)
  rainLines.visible = false
  scene.add(rainLines)

  // Subtle floating night fireflies / warm evening motes
  const moteCount = 48
  const motePos = new Float32Array(moteCount * 3)
  const moteBase = new Float32Array(moteCount * 3)
  for (let i = 0; i < moteCount; i++) {
    const mx = 4 + Math.random() * (worldW - 8)
    const my = 0.7 + Math.random() * 2.6
    const mz = 4 + Math.random() * (worldH - 8)
    moteBase[i * 3] = mx
    moteBase[i * 3 + 1] = my
    moteBase[i * 3 + 2] = mz
    motePos[i * 3] = mx
    motePos[i * 3 + 1] = my
    motePos[i * 3 + 2] = mz
  }
  const moteGeo = new THREE.BufferGeometry()
  moteGeo.setAttribute('position', new THREE.BufferAttribute(motePos, 3))
  const moteMat = new THREE.PointsMaterial({
    color: '#ffe07d',
    size: 0.22,
    transparent: true,
    opacity: 0,
    depthWrite: false,
  })
  const motes = new THREE.Points(moteGeo, moteMat)
  scene.add(motes)

  // Gentle 3D falling snowflakes (auto-enabled on snow_village skin or winter season!)
  const snowCount = 240
  const snowPos = new Float32Array(snowCount * 3)
  const snowSeeds = new Float32Array(snowCount * 3)
  for (let i = 0; i < snowCount; i++) {
    snowSeeds[i * 3] = Math.random() * worldW
    snowSeeds[i * 3 + 1] = Math.random() * 18
    snowSeeds[i * 3 + 2] = Math.random() * worldH
  }
  const snowGeo = new THREE.BufferGeometry()
  snowGeo.setAttribute('position', new THREE.BufferAttribute(snowPos, 3))
  const snowMat = new THREE.PointsMaterial({
    color: '#f2f8ff',
    size: 0.24,
    transparent: true,
    opacity: 0.82,
    depthWrite: false,
  })
  const snowPoints = new THREE.Points(snowGeo, snowMat)
  snowPoints.visible = Boolean(skin.hasSnow)
  scene.add(snowPoints)

  // Chimney smoke puffs gently drifting up from buildings with chimneys
  const smokeCount = 36
  const smokePos = new Float32Array(smokeCount * 3)
  const smokeGeo = new THREE.BufferGeometry()
  smokeGeo.setAttribute('position', new THREE.BufferAttribute(smokePos, 3))
  const smokeMat = new THREE.PointsMaterial({
    color: '#e6e2da',
    size: 0.56,
    transparent: true,
    opacity: 0.34,
    depthWrite: false,
  })
  const smokePoints = new THREE.Points(smokeGeo, smokeMat)
  scene.add(smokePoints)

  const update = (
    minutesOfDay: number,
    isRainy: boolean,
    dt: number,
    elapsedSec: number,
    buildings: BuiltHd2dBuilding[],
    lampLights: THREE.PointLight[],
    lampEmissiveMats: THREE.MeshStandardMaterial[],
  ) => {
    const mins = ((minutesOfDay % 1440) + 1440) % 1440

    // Compute smooth daylight / dusk / night blend weights
    let nightFactor = 0
    let duskFactor = 0
    if (mins < 330 || mins >= 1200) {
      nightFactor = 1
    } else if (mins < 460) {
      // Dawn transition (05:30 -> 07:40)
      const t = (mins - 330) / 130
      nightFactor = 1 - t
      duskFactor = Math.sin(t * Math.PI) * 0.85
    } else if (mins < 1020) {
      // Full day (07:40 -> 17:00)
      nightFactor = 0
      duskFactor = 0
    } else {
      // Golden dusk -> Night (17:00 -> 20:00)
      const t = (mins - 1020) / 180
      nightFactor = Math.max(0, (t - 0.35) / 0.65)
      duskFactor = Math.sin(t * Math.PI)
    }

    // Blend sky & fog colors
    lerpColor(skyDay, skyNight, nightFactor, tmpSky)
    lerpColor(tmpSky, skyDusk, duskFactor * 0.68, tmpSky)
    lerpColor(fogDay, fogNight, nightFactor, tmpFog)
    lerpColor(tmpFog, fogDusk, duskFactor * 0.65, tmpFog)
    if (isRainy) {
      tmpSky.lerp(rainTint, 0.38)
      tmpFog.lerp(rainTint, 0.38)
    }

    ;(scene.background as THREE.Color).copy(tmpSky)
    fog.color.copy(tmpFog)

    // Sun/Moon arc across sky
    const sunProgress = Math.max(0, Math.min(1, (mins - 330) / 870))
    const sunAngle = sunProgress * Math.PI
    if (nightFactor < 0.85) {
      const sunX = cx + Math.cos(sunAngle) * 26
      const sunY = Math.max(9, Math.sin(sunAngle) * 30)
      dirLight.position.set(sunX, sunY, cz + 14)
    } else {
      dirLight.position.set(cx - 14, 24, cz + 12)
    }

    lerpColor(sunColorDay, moonColorNight, nightFactor, tmpSun)
    lerpColor(tmpSun, sunColorDusk, duskFactor * 0.72, tmpSun)
    dirLight.color.copy(tmpSun)
    const rainDim = isRainy ? 0.72 : 1.0
    dirLight.intensity = (1.52 * (1 - nightFactor) + 0.44 * nightFactor) * rainDim

    lerpColor(hemiSkyDay, hemiSkyNight, nightFactor, tmpHemiSky)
    lerpColor(hemiGroundDay, hemiGroundNight, nightFactor, tmpHemiGnd)
    hemi.color.copy(tmpHemiSky)
    hemi.groundColor.copy(tmpHemiGnd)
    hemi.intensity = (0.76 * (1 - nightFactor) + 0.42 * nightFactor) * (isRainy ? 0.86 : 1.0)

    // Warm streetlamps & glowing windows ramp up smoothly at dusk/night!
    const lampStrength = Math.max(nightFactor, duskFactor * 0.75)
    const flicker = 0.94 + Math.sin(elapsedSec * 6.4) * 0.06
    for (const pt of lampLights) {
      pt.intensity = lampStrength * 7.8 * flicker
    }
    for (const lm of lampEmissiveMats) {
      lm.emissiveIntensity = 0.12 + lampStrength * 2.1 * flicker
    }
    for (const b of buildings) {
      for (const wm of b.windowMaterials) {
        wm.emissiveIntensity = 0.05 + lampStrength * 1.45
      }
      for (const pm of b.porchLanternMats) {
        pm.emissiveIntensity = 0.16 + lampStrength * 1.9 * flicker
      }
    }

    // Night fireflies
    moteMat.opacity = Math.max(0, (lampStrength - 0.25) * 0.85)
    if (moteMat.opacity > 0.02) {
      const posAttr = moteGeo.getAttribute('position') as THREE.BufferAttribute
      for (let i = 0; i < moteCount; i++) {
        posAttr.setXYZ(
          i,
          moteBase[i * 3] + Math.sin(elapsedSec * 0.9 + i * 1.7) * 0.65,
          moteBase[i * 3 + 1] + Math.sin(elapsedSec * 1.4 + i * 2.3) * 0.35,
          moteBase[i * 3 + 2] + Math.cos(elapsedSec * 0.8 + i * 1.3) * 0.65,
        )
      }
      posAttr.needsUpdate = true
    }

    // 3D Snowfall in snow village / winter
    snowPoints.visible = Boolean(skin.hasSnow)
    if (snowPoints.visible) {
      const sAttr = snowGeo.getAttribute('position') as THREE.BufferAttribute
      for (let i = 0; i < snowCount; i++) {
        snowSeeds[i * 3] += Math.sin(elapsedSec * 0.9 + i) * dt * 0.75
        snowSeeds[i * 3 + 1] -= dt * 2.1
        if (snowSeeds[i * 3 + 1] < 0) {
          snowSeeds[i * 3] = Math.random() * worldW
          snowSeeds[i * 3 + 1] = 15 + Math.random() * 4
          snowSeeds[i * 3 + 2] = Math.random() * worldH
        }
        sAttr.setXYZ(i, snowSeeds[i * 3], snowSeeds[i * 3 + 1], snowSeeds[i * 3 + 2])
      }
      sAttr.needsUpdate = true
    }

    // Chimney smoke wisps drifting softly up from chimneys
    const chimneys = buildings.filter((b) => b.placed.blueprint.hasChimney)
    smokePoints.visible = chimneys.length > 0
    if (chimneys.length > 0) {
      const smAttr = smokeGeo.getAttribute('position') as THREE.BufferAttribute
      for (let i = 0; i < smokeCount; i++) {
        const b = chimneys[i % chimneys.length]
        const cycle = ((elapsedSec * 0.38 + (i / smokeCount) * 3.1) % 1)
        const baseX = b.placed.cx + b.placed.blueprint.widthTiles * 0.26
        const baseZ = b.placed.cz - b.placed.blueprint.depthTiles * 0.18
        const baseY = b.baseRoofY + 1.85
        smAttr.setXYZ(
          i,
          baseX + Math.sin(elapsedSec * 1.1 + i) * 0.25 + cycle * 0.9,
          baseY + cycle * 3.2,
          baseZ + Math.cos(elapsedSec * 0.8 + i) * 0.2,
        )
      }
      smAttr.needsUpdate = true
    }

    // 3D Rain streaks
    rainLines.visible = isRainy && !skin.hasSnow
    if (isRainy) {
      const posAttr = rainGeo.getAttribute('position') as THREE.BufferAttribute
      for (let i = 0; i < rainCount; i++) {
        rainSeeds[i * 3] -= dt * 2.4
        rainSeeds[i * 3 + 1] -= dt * 16.5
        if (rainSeeds[i * 3 + 1] < 0) {
          rainSeeds[i * 3] = Math.random() * worldW
          rainSeeds[i * 3 + 1] = 14 + Math.random() * 5
          rainSeeds[i * 3 + 2] = Math.random() * worldH
        }
        const rx = rainSeeds[i * 3]
        const ry = rainSeeds[i * 3 + 1]
        const rz = rainSeeds[i * 3 + 2]
        posAttr.setXYZ(i * 2, rx, ry, rz)
        posAttr.setXYZ(i * 2 + 1, rx - 0.18, ry - 0.72, rz)
      }
      posAttr.needsUpdate = true
    }
  }

  return {
    update,
    dispose: () => {
      rainGeo.dispose()
      rainMat.dispose()
      moteGeo.dispose()
      moteMat.dispose()
      snowGeo.dispose()
      snowMat.dispose()
      smokeGeo.dispose()
      smokeMat.dispose()
    },
  }
}

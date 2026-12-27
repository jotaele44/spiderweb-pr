import fs from 'node:fs'
import path from 'node:path'
import { chromium, firefox, webkit } from 'playwright'

const BASE_URL = process.env.GUI_BASE_URL || 'http://127.0.0.1:5173'
const outDir = path.resolve(process.env.GUI_ARTIFACT_DIR || 'artifacts/gui-runtime-matrix')
fs.mkdirSync(outDir, { recursive: true })

const modules = ['Command', 'Finance', 'Spatial', 'Anomaly', 'Graph', 'Query']
const moduleReadyHeadings = {
  Command: 'Command Center',
  Finance: 'Finance Intelligence',
  Spatial: 'Spatial Intelligence',
  Anomaly: 'Anomaly Workbench',
  Graph: 'Investigation Graph',
  Query: 'Query Layer',
}
const viewports = [320, 375, 768, 1280, 1440, 1920].map((width) => ({ width, height: width < 768 ? 844 : 900 }))
const engines = { chromium, firefox, webkit }
const results = []
let failed = false
const RASTER_FADE_HORIZON_MS = 300
const deterministicRasterTile = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
  'base64',
)
// Minimal valid MVT: one empty layer named "municipios", version=2, extent=4096.
const deterministicMunicipiosMvt = Buffer.from('GhF4AgoKbXVuaWNpcGlvcyiAIA==', 'base64')
const deterministicMunicipiosGeoJson = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      id: '72127',
      properties: { GEOID: '72127', NAME: 'San Juan' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-66.20, 18.35],
          [-66.00, 18.35],
          [-66.00, 18.50],
          [-66.20, 18.50],
          [-66.20, 18.35],
        ]],
      },
    },
  ],
}

function record(entry) {
  results.push(entry)
  if (entry.status === 'FAIL') failed = true
}

async function waitForStableVisual(page, locator) {
  let previous = null
  let consecutiveMatches = 0
  for (let sample = 1; sample <= 30; sample += 1) {
    const current = await locator.screenshot({ animations: 'disabled' })
    if (previous?.equals(current)) {
      consecutiveMatches += 1
      if (consecutiveMatches >= 2) return sample
    } else {
      consecutiveMatches = 0
    }
    previous = current
    await page.waitForTimeout(100)
  }
  throw new Error('Spatial map canvas did not reach three consecutive identical visual samples')
}

async function waitForBasemapRequestQuiescence(page, externalFixtures) {
  let previous = externalFixtures.basemapTileRequests
  let consecutiveQuietSamples = 0
  for (let sample = 1; sample <= 60; sample += 1) {
    await page.waitForTimeout(100)
    const current = externalFixtures.basemapTileRequests
    if (current > 0 && current === previous) {
      consecutiveQuietSamples += 1
      if (consecutiveQuietSamples >= 5) return sample
    } else {
      consecutiveQuietSamples = 0
    }
    previous = current
  }
  throw new Error('Basemap tile requests did not become quiescent')
}

// Spatial panels start closed (spatial-first profile). Layer rows live in the
// Layers panel, so open it before asserting on them.
async function openLayersPanel(page) {
  const toggle = page.getByRole('button', { name: 'Layers', exact: true })
  await toggle.waitFor({ state: 'visible', timeout: 30000 })
  if ((await toggle.getAttribute('aria-pressed')) !== 'true') await toggle.click()
}

const mapBox = (page) =>
  page.evaluate(() => {
    const el = document.querySelector('.map-col')
    if (!el) return null
    const r = el.getBoundingClientRect()
    return { x: r.x, y: r.y, width: r.width, height: r.height, vw: innerWidth, vh: innerHeight }
  })

// Federation GUI standard 4.1: the map fills the whole window, with the 18px
// classification banner and all other chrome overlaid on it, and no overlay
// changes its size.
async function checkSpatialFirst(page) {
  const sameBox = (a, b) => a && b && a.x === b.x && a.y === b.y && a.width === b.width && a.height === b.height
  const before = await mapBox(page)
  const fillsViewport = Boolean(
    before && before.x === 0 && before.y === 0 && before.width === before.vw && before.height === before.vh,
  )
  let unchanged = true
  // Below 768px the rail is a modal sheet and the inspector a drawer; both have
  // their own tests. Here only the non-modal overlays are toggled.
  const controls = before && before.vw >= 768
    ? ['Anomalies', 'Layers', 'Toggle inspector', 'Toggle left rail']
    : ['Anomalies', 'Layers']
  for (const name of controls) {
    const control = page.getByRole('button', { name, exact: true })
    if (!(await control.isVisible())) continue
    await control.click()
    await page.waitForTimeout(350)
    unchanged &&= sameBox(before, await mapBox(page))
    await control.click()
    await page.waitForTimeout(350)
    unchanged &&= sameBox(before, await mapBox(page))
  }
  await page.getByRole('button', { name: 'Map only', exact: true }).click()
  const restore = page.getByRole('button', { name: 'Show controls', exact: true })
  await restore.waitFor({ state: 'visible', timeout: 5000 })
  unchanged &&= sameBox(before, await mapBox(page))
  await page.keyboard.press('Escape')
  await restore.waitFor({ state: 'hidden', timeout: 5000 })
  const controlsRestored = await page.getByRole('button', { name: 'Layers', exact: true }).isVisible()
  return { fillsViewport, unchanged, controlsRestored, box: before }
}

async function waitForModuleReady(page, moduleName, externalFixtures, graphics) {
  const panel = page.locator('#module-panel')
  const readyHeading = moduleReadyHeadings[moduleName]
  const loadingPlaceholder = panel.getByText(/^Loading module(?:…|\.\.\.)$/)
  let basemapQuiescenceSamples

  await panel.getByRole('heading', { name: readyHeading, exact: true }).waitFor({
    state: 'visible',
    timeout: 30000,
  })
  await loadingPlaceholder.waitFor({ state: 'hidden', timeout: 30000 })
  let graphicsUnavailableVisible = false
  if (moduleName === 'Spatial') {
    const hasGraphics = Boolean(graphics?.webgl || graphics?.webgl2)
    if (hasGraphics) {
      await openLayersPanel(page)
      await panel.getByRole('button', { name: 'Municipios rendered', exact: true }).waitFor({
        state: 'visible',
        timeout: 30000,
      })
      basemapQuiescenceSamples = await waitForBasemapRequestQuiescence(page, externalFixtures)
      await page.waitForTimeout(RASTER_FADE_HORIZON_MS)
    } else {
      const unavailable = panel.getByRole('alert').filter({ hasText: 'Spatial graphics unavailable' })
      await unavailable.waitFor({ state: 'visible', timeout: 30000 })
      graphicsUnavailableVisible = await unavailable.isVisible()
    }
  }
  await page.evaluate(async () => {
    await document.fonts.ready
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  })
  const visualStabilitySamples =
    moduleName === 'Spatial' && Boolean(graphics?.webgl || graphics?.webgl2)
      ? await waitForStableVisual(page, panel.locator('.maplibregl-canvas'))
      : undefined

  return {
    readyHeading,
    readyHeadingVisible: await panel.getByRole('heading', { name: readyHeading, exact: true }).isVisible(),
    loadingPlaceholderVisible: await loadingPlaceholder.isVisible(),
    basemapTileRequests: externalFixtures.basemapTileRequests,
    basemapQuiescenceSamples,
    visualStabilitySamples,
    graphicsUnavailableVisible,
  }
}

async function installDeterministicExternalFixtures(context, { mockMunicipios = true } = {}) {
  const state = {
    basemapTileRequests: 0,
    municipiosGeoJsonRequests: 0,
    municipiosTileJsonRequests: 0,
    municipiosMvtRequests: 0,
  }
  await context.route('https://tile.openstreetmap.org/**', async (route) => {
    state.basemapTileRequests += 1
    await route.fulfill({ status: 200, contentType: 'image/png', body: deterministicRasterTile })
  })
  await context.route('**/geo/municipios.geojson', async (route) => {
    state.municipiosGeoJsonRequests += 1
    await route.fulfill({
      status: 200,
      contentType: 'application/geo+json',
      body: JSON.stringify(deterministicMunicipiosGeoJson),
    })
  })
  if (mockMunicipios) {
    await context.route('**/tiles/municipios**', async (route) => {
      const requestUrl = new URL(route.request().url())
      if (requestUrl.pathname === '/tiles/municipios') {
        state.municipiosTileJsonRequests += 1
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            minzoom: 0,
            maxzoom: 14,
            tiles: [`${BASE_URL}/tiles/municipios/{z}/{x}/{y}`],
            vector_layers: [{ id: 'municipios' }],
          }),
        })
        return
      }
      state.municipiosMvtRequests += 1
      await route.fulfill({
        status: 200,
        contentType: 'application/vnd.mapbox-vector-tile',
        body: deterministicMunicipiosMvt,
      })
    })
  }
  return state
}

for (const [engineName, engine] of Object.entries(engines)) {
  const launchOptions =
    engineName === 'firefox'
      ? {
          headless: true,
          firefoxUserPrefs: {
            'webgl.disabled': false,
            'webgl.force-enabled': true,
            'gfx.webrender.all': true,
            'layers.acceleration.force-enabled': true,
          },
        }
      : { headless: true }
  const browser = await engine.launch(launchOptions)
  try {
    for (const viewport of viewports) {
      const context = await browser.newContext({ viewport, reducedMotion: 'no-preference' })
      const externalFixtures = await installDeterministicExternalFixtures(context)
      const page = await context.newPage()
      const runtimeErrors = []
      let graphics = null
      page.on('pageerror', (error) => runtimeErrors.push(`page error: ${String(error)}`))
      page.on('console', (message) => {
        if (/The above error occurred|Unhandled render error|There is no style added|feature id is required|maplibre-gl-worker/i.test(message.text())) {
          runtimeErrors.push(`console ${message.type()}: ${message.text()}`)
        }
      })

      try {
        await page.goto(BASE_URL, { waitUntil: 'domcontentloaded', timeout: 30000 })
        graphics = await page.evaluate(() => {
          const webglCanvas = document.createElement('canvas')
          const webgl2Canvas = document.createElement('canvas')
          return {
            webgl: Boolean(webglCanvas.getContext('webgl')),
            webgl2: Boolean(webgl2Canvas.getContext('webgl2')),
          }
        })
        await page.getByRole('tab', { name: 'Command', exact: true }).waitFor({ timeout: 30000 })
        // Before any map starts: Playwright never sees the MapLibre worker's
        // request finish, so network idle cannot be reached after that. The
        // Spatial tab waits for its basemap requests to settle instead.
        await page.waitForLoadState('networkidle', { timeout: 30000 })

        for (const moduleName of modules) {
          const errorOffset = runtimeErrors.length
          const tab = page.getByRole('tab', { name: moduleName, exact: true })
          await tab.click()
          const readiness = await waitForModuleReady(page, moduleName, externalFixtures, graphics)
          const selected = await tab.getAttribute('aria-selected')
          const spatialFirst = moduleName === 'Spatial' ? await checkSpatialFirst(page) : undefined
          const moduleErrors = runtimeErrors.slice(errorOffset)
          const layout = await page.evaluate(() => ({
            scrollWidth: document.documentElement.scrollWidth,
            clientWidth: document.documentElement.clientWidth,
            bodyScrollWidth: document.body.scrollWidth,
            bodyClientWidth: document.body.clientWidth,
          }))
          const horizontalOverflow =
            layout.scrollWidth > layout.clientWidth + 1 ||
            layout.bodyScrollWidth > layout.bodyClientWidth + 1
          const file = `${engineName}-${viewport.width}-${moduleName.toLowerCase()}.png`
          await page.screenshot({ path: path.join(outDir, file), fullPage: true, animations: 'disabled' })
          record({
            engine: engineName,
            viewport: viewport.width,
            surface: moduleName,
            status:
              selected === 'true' &&
              readiness.readyHeadingVisible &&
              !readiness.loadingPlaceholderVisible &&
              (moduleName !== 'Spatial' ||
                (graphics?.webgl || graphics?.webgl2
                  ? readiness.basemapTileRequests > 0
                  : readiness.graphicsUnavailableVisible)) &&
              (!spatialFirst ||
                (spatialFirst.fillsViewport && spatialFirst.unchanged && spatialFirst.controlsRestored)) &&
              moduleErrors.length === 0 &&
              !horizontalOverflow
                ? 'PASS'
                : 'FAIL',
            aria_selected: selected,
            ...(spatialFirst
              ? {
                  map_fills_viewport: spatialFirst.fillsViewport,
                  map_unchanged_by_overlays: spatialFirst.unchanged,
                  immersive_controls_restored: spatialFirst.controlsRestored,
                  map_box: spatialFirst.box,
                }
              : {}),
            ready_heading: readiness.readyHeading,
            ready_heading_visible: readiness.readyHeadingVisible,
            loading_placeholder_visible: readiness.loadingPlaceholderVisible,
            ...(moduleName === 'Spatial'
              ? {
                  basemap_tile_requests: readiness.basemapTileRequests,
                  basemap_quiescence_samples: readiness.basemapQuiescenceSamples,
                  raster_fade_horizon_ms: RASTER_FADE_HORIZON_MS,
                  visual_stability_samples: readiness.visualStabilitySamples,
                  graphics_unavailable_visible: readiness.graphicsUnavailableVisible,
                  graphics,
                }
              : {}),
            page_errors: moduleErrors,
            horizontal_overflow: horizontalOverflow,
            layout,
            screenshot: file,
          })
        }

        const keyboardTarget = page.getByRole('tab', { name: 'Finance', exact: true })
        await keyboardTarget.focus()
        await page.keyboard.press('Enter')
        await page.waitForTimeout(50)
        const focused = await page.evaluate(() => {
          const el = document.activeElement
          if (!el || el === document.body) return null
          const style = getComputedStyle(el)
          const rect = el.getBoundingClientRect()
          return {
            tag: el.tagName,
            text: (el.textContent || '').trim().slice(0, 80),
            visible: style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0,
          }
        })
        record({
          engine: engineName,
          viewport: viewport.width,
          mode: 'keyboard-only',
          status: focused?.visible && (await keyboardTarget.getAttribute('aria-selected')) === 'true' ? 'PASS' : 'FAIL',
          focused,
          target: 'Finance tab',
          key: 'Enter',
        })

        await page.evaluate(() => { document.documentElement.style.zoom = '2' })
        const zoomLayout = await page.evaluate(() => ({
          scrollWidth: document.documentElement.scrollWidth,
          clientWidth: document.documentElement.clientWidth,
          bodyWidth: document.body.getBoundingClientRect().width,
        }))
        record({
          engine: engineName,
          viewport: viewport.width,
          mode: 'css-200%-zoom-surrogate',
          status: Number.isFinite(zoomLayout.scrollWidth) && zoomLayout.scrollWidth > 0 ? 'PASS' : 'FAIL',
          note: 'CSS zoom stress only; not credited as native browser 200% zoom certification.',
          layout: zoomLayout,
        })
      } catch (error) {
        record({
          engine: engineName,
          viewport: viewport.width,
          status: 'FAIL',
          error: String(error),
          runtime_errors: runtimeErrors,
          graphics,
        })
      } finally {
        await context.close()
      }
    }

    const reduced = await browser.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: 'reduce' })
    await installDeterministicExternalFixtures(reduced)
    const reducedPage = await reduced.newPage()
    try {
      await reducedPage.goto(BASE_URL, { waitUntil: 'domcontentloaded', timeout: 30000 })
      const matches = await reducedPage.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches)
      record({ engine: engineName, viewport: 1280, mode: 'reduced-motion', status: matches ? 'PASS' : 'FAIL' })
    } catch (error) {
      record({ engine: engineName, viewport: 1280, mode: 'reduced-motion', status: 'FAIL', error: String(error) })
    } finally {
      await reduced.close()
    }
  } finally {
    await browser.close()
  }
}

const densityBrowser = await chromium.launch({ headless: true })
try {
  const context = await densityBrowser.newContext({ viewport: { width: 1280, height: 900 } })
  const externalFixtures = await installDeterministicExternalFixtures(context, { mockMunicipios: false })
  const page = await context.newPage()
  const pageErrors = []
  const spatialRuntimeErrors = []
  let attempts = 0
  page.on('pageerror', (error) => pageErrors.push(String(error)))
  page.on('console', (message) => {
    if (/feature id is required|removeFeatureState|setFeatureState|maplibre-gl-worker|no style added/i.test(message.text())) {
      spatialRuntimeErrors.push(message.text())
    }
  })
  await page.route('**/geo/municipios/density**', async (route) => {
    attempts += 1
    if (attempts === 1) {
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'matrix retry probe' }),
      })
      return
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        by_geoid: { '72127': 2 },
        matched_count: 2,
        unmatched: 1,
        total_features: 3,
        scope: { identity_effect: 'NONE', state: 'CANDIDATE_NOT_IDENTITY' },
      }),
    })
  })

  try {
    await page.goto(BASE_URL, { waitUntil: 'domcontentloaded', timeout: 30000 })
    await page.getByRole('tab', { name: 'Command', exact: true }).waitFor({ timeout: 30000 })
    await page.getByRole('tab', { name: 'Spatial', exact: true }).click()
    await openLayersPanel(page)
    await page.getByRole('button', { name: /Municipios rendered/ }).waitFor({ timeout: 30000 })
    const densityButton = page.getByRole('button', { name: /Gazetteer density/ })
    await densityButton.waitFor({ timeout: 30000 })
    await densityButton.click()
    await page.getByRole('alert').filter({ hasText: 'Density unavailable' }).waitFor()
    await page.getByRole('button', { name: 'retry', exact: true }).click()
    await page.getByRole('status').filter({ hasText: '2 matched · 1 unresolved · 3 total' }).waitFor()
    await densityButton.click()
    await page.waitForTimeout(250)
    record({
      engine: 'chromium',
      viewport: 1280,
      mode: 'spatial-density-retry-and-cleanup',
      status: externalFixtures.basemapTileRequests > 0 && externalFixtures.municipiosGeoJsonRequests > 0 && attempts === 2 && pageErrors.length === 0 && spatialRuntimeErrors.length === 0 ? 'PASS' : 'FAIL',
      basemap_tile_requests: externalFixtures.basemapTileRequests,
      municipios_geojson_requests: externalFixtures.municipiosGeoJsonRequests,
      attempts,
      page_errors: pageErrors,
      spatial_runtime_errors: spatialRuntimeErrors,
    })
  } catch (error) {
    record({
      engine: 'chromium',
      viewport: 1280,
      mode: 'spatial-density-retry-and-cleanup',
      status: 'FAIL',
      error: String(error),
      basemap_tile_requests: externalFixtures.basemapTileRequests,
      municipios_geojson_requests: externalFixtures.municipiosGeoJsonRequests,
      attempts,
      page_errors: pageErrors,
      spatial_runtime_errors: spatialRuntimeErrors,
    })
  } finally {
    await context.close()
  }
} finally {
  await densityBrowser.close()
}

const summary = {
  schema_version: '1.1',
  app: 'spiderweb-pr',
  architecture: 'single-workbench-six-modules',
  engines: Object.keys(engines),
  viewports: viewports.map((v) => v.width),
  expected_surface_cells: Object.keys(engines).length * viewports.length * modules.length,
  observed_surface_cells: results.filter((r) => r.surface).length,
  failures: results.filter((r) => r.status === 'FAIL').length,
  native_200_percent_zoom_certified: false,
  results,
}
fs.writeFileSync(path.join(outDir, 'summary.json'), JSON.stringify(summary, null, 2) + '\n')
const failedResults = results.filter((r) => r.status === 'FAIL')
console.log(JSON.stringify({
  expected_surface_cells: summary.expected_surface_cells,
  observed_surface_cells: summary.observed_surface_cells,
  failures: summary.failures,
  failed_results: failedResults,
}, null, 2))
process.exit(failed ? 1 : 0)

#!/usr/bin/env node
/**
 * P3-02G local-only synthetic floor demo.
 *
 * This script imports the explicitly synthetic fixture, marks its snapshots as
 * reviewed for demo execution, validates readiness, initializes floor-mode SIR,
 * and runs the simulation. It refuses non-loopback API hosts by design.
 */
import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { randomUUID } from 'node:crypto'

const apiUrl = new URL(process.env.API_BASE_URL ?? 'http://127.0.0.1:8000')
const allowedHosts = new Set(['127.0.0.1', 'localhost', '[::1]'])
if (!allowedHosts.has(apiUrl.hostname)) {
  throw new Error('Refusing to run synthetic demo against a non-local API. Set API_BASE_URL to http://127.0.0.1:8000.')
}
if (apiUrl.protocol !== 'http:' && apiUrl.protocol !== 'https:') {
  throw new Error('API_BASE_URL must use HTTP or HTTPS.')
}

async function resolveDatabaseUrl() {
  if (process.env.DATABASE_URL) return process.env.DATABASE_URL
  try {
    const envText = await readFile(resolve('.env'), 'utf8')
    const match = envText.match(/^\\s*DATABASE_URL\\s*=\\s*(.*?)\\s*$/m)
    if (match) return match[1].replace(/^['"]|['"]$/g, '')
  } catch {
    // The caller may provide DATABASE_URL through the process environment.
  }
  return null
}

const databaseUrl = await resolveDatabaseUrl()
if (!databaseUrl) {
  throw new Error('Refusing to run without DATABASE_URL. Set it to a disposable local PostGIS database (or put it in the repository .env).')
}
let databaseHost
try {
  databaseHost = new URL(databaseUrl).hostname
} catch {
  throw new Error('DATABASE_URL is not a valid PostgreSQL URL.')
}
if (!allowedHosts.has(databaseHost)) {
  throw new Error('Refusing to run: DATABASE_URL does not point to localhost/127.0.0.1/::1. This prevents synthetic writes to Neon or another remote database.')
}

const fixturePath = resolve(process.argv[2] ?? 'data/floors/floor-synthetic-demo.json')
const fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
if (
  fixture.source_type !== 'other' ||
  typeof fixture.source_reference !== 'string' ||
  !fixture.source_reference.startsWith('SYNTHETIC:')
) {
  throw new Error('Fixture provenance is not explicitly marked SYNTHETIC; refusing to import.')
}

async function api(path, { method = 'GET', body } = {}) {
  const response = await fetch(new URL(path, apiUrl), {
    method,
    headers: body === undefined ? {} : { 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const raw = await response.text()
  let payload
  try { payload = raw ? JSON.parse(raw) : null } catch { payload = raw }
  if (!response.ok) {
    throw new Error(`${method} ${path} failed (${response.status}): ${JSON.stringify(payload)}`)
  }
  return payload
}

console.log(`API: ${apiUrl.origin}`)
console.log(`Fixture: ${fixturePath}`)
console.log('WARNING: synthetic values are fictional and are not epidemiological observations.')

const imported = await api('/api/v1/floors/import', { method: 'POST', body: fixture })
const importedBuildings = imported?.data?.buildings
if (!Array.isArray(importedBuildings) || importedBuildings.length !== fixture.buildings.length) {
  throw new Error('Import response did not contain the expected building/floor IDs.')
}

const initializedBuildings = []
for (let buildingIndex = 0; buildingIndex < fixture.buildings.length; buildingIndex += 1) {
  const sourceBuilding = fixture.buildings[buildingIndex]
  const importedBuilding = importedBuildings.find((item) => item.building_id === sourceBuilding.building_id)
  if (!importedBuilding || importedBuilding.floor_ids.length !== sourceBuilding.floors.length) {
    throw new Error(`Import result mismatch for building ${sourceBuilding.building_id}.`)
  }

  for (const floorId of importedBuilding.floor_ids) {
    await api(`/api/v1/floors/${floorId}/population/1/verify`, {
      method: 'POST',
      body: { verification_status: 'verified' },
    })
  }

  const readiness = await api(
    `/api/v1/buildings/${sourceBuilding.building_id}/floors/validate-population`,
    { method: 'POST', body: { population: sourceBuilding.population } },
  )
  if (!readiness.floor_mode_eligible || readiness.reasons.length > 0) {
    throw new Error(`Floor readiness failed for ${sourceBuilding.building_id}: ${readiness.reasons.join(', ')}`)
  }

  initializedBuildings.push({
    building_id: sourceBuilding.building_id,
    population: sourceBuilding.population,
    floors: importedBuilding.floor_ids.map((floorId, floorIndex) => ({
      floor_id: floorId,
      // Deterministic seed: only the first floor starts infected.
      initial_infected: buildingIndex === 0 && floorIndex === 0 ? 2 : 0,
      initial_recovered: 0,
    })),
  })
}

const initialized = await api('/api/v1/simulations/initialize-floor', {
  method: 'POST',
  body: { request_id: randomUUID(), buildings: initializedBuildings },
})
const simulationId = initialized?.simulation_id
if (!simulationId) throw new Error('initialize-floor did not return simulation_id.')

const run = await api(`/api/v1/simulations/${simulationId}/run`, {
  method: 'POST',
  body: { radius_m: 100, beta: 0.25, gamma: 0.08, dt: 0.1, steps: 30 },
})

const summary = await api(`/api/v1/simulations/${simulationId}`)
console.log(JSON.stringify({
  simulation_id: simulationId,
  status: summary.status,
  simulation_mode: summary.simulation_mode,
  buildings: fixture.buildings.length,
  floors: fixture.buildings.reduce((sum, building) => sum + building.floors.length, 0),
  population_total: fixture.buildings.reduce((sum, building) => sum + building.population, 0),
  initial_infected_total: 2,
  run,
  time_step_count: summary.time_step_count,
  demo_only: true,
  next_step: `Open the frontend and load simulation ${simulationId}; select floor mode results and move the time-step slider.`,
}, null, 2))

#!/usr/bin/env node
/**
 * P3-02G Neon/deployed-API demo runner.
 *
 * It never connects directly to PostgreSQL. Synthetic region/buildings/floors
 * are provisioned atomically by the protected API endpoint. Reuse the same
 * P3_02G_RUN_ID to make provisioning retries idempotent.
 */
import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'

const apiValue = process.env.API_BASE_URL
if (!apiValue) throw new Error('Set API_BASE_URL to the deployed HTTPS API URL.')
const apiUrl = new URL(apiValue)
if (apiUrl.protocol !== 'https:' || ['localhost', '127.0.0.1', '[::1]'].includes(apiUrl.hostname)) {
  throw new Error('P3-02G Neon runner requires a deployed HTTPS API; local/loopback URLs are refused.')
}

const provisioningToken = process.env.P3_02G_PROVISIONING_TOKEN
if (!provisioningToken || provisioningToken.length < 32) {
  throw new Error('Set P3_02G_PROVISIONING_TOKEN (at least 32 characters) in this one-off runner environment.')
}
const runId = process.env.P3_02G_RUN_ID
if (!runId || !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(runId)) {
  throw new Error('Set P3_02G_RUN_ID to a UUID. Reuse it when retrying the same demo.')
}
const longitude = Number(process.env.P3_02G_CENTER_LONGITUDE)
const latitude = Number(process.env.P3_02G_CENTER_LATITUDE)
if (!Number.isFinite(longitude) || !Number.isFinite(latitude)) {
  throw new Error('Set P3_02G_CENTER_LONGITUDE and P3_02G_CENTER_LATITUDE to the schematic demo center.')
}

const fixturePath = resolve(process.argv[2] ?? 'data/floors/floor-synthetic-demo.json')
const fixture = JSON.parse(await readFile(fixturePath, 'utf8'))
if (
  fixture.source_type !== 'other' ||
  typeof fixture.source_reference !== 'string' ||
  !fixture.source_reference.startsWith('SYNTHETIC:') ||
  !Array.isArray(fixture.buildings) ||
  fixture.buildings.length !== 2
) {
  throw new Error('Fixture must contain exactly two explicitly SYNTHETIC demo buildings.')
}
for (const building of fixture.buildings) {
  const floorTotal = building.floors.reduce((sum, floor) => sum + floor.population, 0)
  if (floorTotal !== building.population) {
    throw new Error('Fixture building population must equal the exact sum of its floor populations.')
  }
}

async function api(path, { method = 'GET', body, provisioning = false } = {}) {
  const headers = {}
  if (body !== undefined) headers['content-type'] = 'application/json'
  if (provisioning) headers['x-p3-02g-provisioning-token'] = provisioningToken
  const response = await fetch(new URL(path, apiUrl), {
    method,
    headers,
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
console.log(`Demo run: ${runId}`)
console.log('All generated building geometry and population values are fictional schematic demo data.')

const provisioned = await api('/api/v1/internal/p3-02g/synthetic-demo/provision', {
  method: 'POST',
  provisioning: true,
  body: {
    run_id: runId,
    center_longitude: longitude,
    center_latitude: latitude,
    building_radius_m: 20,
  },
})
if (
  provisioned.run_id !== runId ||
  provisioned.provenance !== 'SYNTHETIC:P3-02G' ||
  provisioned.geometry_kind !== 'schematic_not_surveyed' ||
  !Array.isArray(provisioned.buildings) ||
  provisioned.buildings.length !== fixture.buildings.length
) {
  throw new Error('Protected provisioning endpoint returned an unexpected run/building payload.')
}

const initializedBuildings = []
for (let index = 0; index < fixture.buildings.length; index += 1) {
  const sourceBuilding = fixture.buildings[index]
  const provisionedBuilding = provisioned.buildings[index]
  const expectedFloorPopulations = sourceBuilding.floors.map((floor) => floor.population)
  if (
    provisionedBuilding.floor_ids?.length !== sourceBuilding.floors.length ||
    provisionedBuilding.population !== sourceBuilding.population ||
    JSON.stringify(provisionedBuilding.floor_populations) !== JSON.stringify(expectedFloorPopulations)
  ) {
    throw new Error(`Provisioned per-floor populations do not match the fixture manifest for synthetic building ${index + 1}.`)
  }

  const readiness = await api(
    `/api/v1/buildings/${provisionedBuilding.building_id}/floors/validate-population`,
    { method: 'POST', body: { population: provisionedBuilding.population } },
  )
  if (
    !readiness.floor_mode_eligible ||
    readiness.reasons.length > 0 ||
    readiness.readiness_basis !== 'synthetic_demo_fixture'
  ) {
    throw new Error(`Floor readiness failed for ${provisionedBuilding.building_id}: ${readiness.reasons.join(', ')}`)
  }

  initializedBuildings.push({
    building_id: provisionedBuilding.building_id,
    population: provisionedBuilding.population,
    floors: provisionedBuilding.floor_ids.map((floorId, floorIndex) => ({
      floor_id: floorId,
      initial_infected: index === 0 && floorIndex === 0 ? 2 : 0,
      initial_recovered: 0,
    })),
  })
}

const initialized = await api('/api/v1/simulations/initialize-floor', {
  method: 'POST',
  body: { request_id: runId, buildings: initializedBuildings },
})
const simulationId = initialized?.simulation_id
if (!simulationId) throw new Error('initialize-floor did not return simulation_id.')

const beforeRun = await api(`/api/v1/simulations/${simulationId}`)
const run = beforeRun.status === 'completed'
  ? { status: 'already_completed; skipped duplicate run' }
  : await api(`/api/v1/simulations/${simulationId}/run`, {
      method: 'POST',
      body: { radius_m: 100, beta: 0.25, gamma: 0.08, dt: 0.1, steps: 30 },
    })
const summary = await api(`/api/v1/simulations/${simulationId}`)
console.log(JSON.stringify({
  run_id: runId,
  region_id: provisioned.region_id,
  simulation_id: simulationId,
  status: summary.status,
  simulation_mode: summary.simulation_mode,
  buildings: provisioned.buildings.length,
  floors: provisioned.buildings.reduce((sum, building) => sum + building.floor_ids.length, 0),
  population_total: provisioned.buildings.reduce((sum, building) => sum + building.population, 0),
  initial_infected_total: 2,
  run,
  time_step_count: summary.time_step_count,
  demo_only: true,
  next_step: `Open the frontend and load simulation ${simulationId}; select floor mode results and move the time-step slider.`,
}, null, 2))

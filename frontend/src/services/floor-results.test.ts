import assert from 'node:assert/strict'
import test from 'node:test'
import {
  findFloorById,
  formatFloorLabel,
  getFloorDisplayRisk,
  getFloorDemoColor,
  groupFloorResultsByBuilding,
  pickDefaultFloorId,
  resolveFloorPick,
  sortFloorsForStack,
  type FloorResultItem,
} from './floor-results.ts'

const BUILDING_A = '11111111-1111-4111-8111-111111111111'
const BUILDING_B = '22222222-2222-4222-8222-222222222222'
const FLOOR_A_GROUND = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
const FLOOR_A_UPPER = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'
const FLOOR_A_ZERO = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc'
const FLOOR_B_GROUND = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd'

function floor(
  floorId: string,
  buildingId: string,
  floorNumber: number,
  overrides: Partial<FloorResultItem> = {},
): FloorResultItem {
  return {
    floor_id: floorId,
    building_id: buildingId,
    region_id: 'region-a',
    floor_number: floorNumber,
    kind: floorNumber > 0 ? 'upper' : 'ground',
    label: String(floorNumber),
    elevation_m: null,
    floor_area_m2: null,
    population: 10,
    susceptible: 9,
    infected: 1,
    recovered: 0,
    infection_ratio: 0.1,
    risk_level: 'medium',
    unclassified_reason: null,
    population_snapshot_id: 'snapshot-a',
    population_version: 1,
    verification_status: 'verified',
    ...overrides,
  }
}

const floors: FloorResultItem[] = [
  floor(FLOOR_A_UPPER, BUILDING_A, 1, { population: 8, infected: 0, susceptible: 8, infection_ratio: 0, risk_level: 'low' }),
  floor(FLOOR_B_GROUND, BUILDING_B, 0, { population: 10, infected: 0, susceptible: 10, infection_ratio: 0, risk_level: 'low' }),
  floor(FLOOR_A_GROUND, BUILDING_A, 0, { population: 12, infected: 1, susceptible: 11 }),
  floor(FLOOR_A_ZERO, BUILDING_A, 2, {
    population: 0,
    susceptible: 0,
    infected: 0,
    recovered: 0,
    infection_ratio: null,
    risk_level: 'unclassified',
    unclassified_reason: 'zero_population',
  }),
]

test('groups floor rows by building even when the API page is not grouped by building', () => {
  const groups = groupFloorResultsByBuilding(floors)

  assert.equal(groups.length, 2)
  assert.equal(groups[0].buildingId, BUILDING_A)
  assert.equal(groups[0].floorCount, 3)
  assert.equal(groups[0].population, 20)
  assert.equal(groups[0].infected, 1)
  assert.deepEqual(
    groups[0].floors.map((item) => item.floor_id),
    [FLOOR_A_GROUND, FLOOR_A_UPPER, FLOOR_A_ZERO],
  )
  assert.equal(groups[1].buildingId, BUILDING_B)
  assert.equal(groups[1].floorCount, 1)
})

test('stack order is top to bottom and keeps deterministic tie-breaking', () => {
  const stack = sortFloorsForStack(floors.slice(0, 3))

  assert.deepEqual(
    stack.map((item) => item.floor_number),
    [1, 0, 0],
  )
  assert.deepEqual(
    stack.map((item) => item.floor_id),
    [FLOOR_A_UPPER, FLOOR_A_GROUND, FLOOR_B_GROUND],
  )
})

test('default floor keeps a valid selection and otherwise picks the lowest floor number', () => {
  const buildingFloors = floors.filter((item) => item.building_id === BUILDING_A)

  assert.equal(pickDefaultFloorId(buildingFloors, FLOOR_A_ZERO), FLOOR_A_ZERO)
  assert.equal(pickDefaultFloorId(buildingFloors, FLOOR_B_GROUND), FLOOR_A_GROUND)
  assert.equal(pickDefaultFloorId(buildingFloors, null), FLOOR_A_GROUND)
  assert.equal(pickDefaultFloorId([], FLOOR_A_GROUND), null)
})

test('floor picking requires valid building and floor UUIDs', () => {
  assert.deepEqual(
    resolveFloorPick({ buildingId: BUILDING_A, floorId: FLOOR_A_GROUND }),
    { buildingId: BUILDING_A, floorId: FLOOR_A_GROUND },
  )
  assert.equal(resolveFloorPick({ buildingId: BUILDING_A }), null)
  assert.equal(resolveFloorPick({ buildingId: 'not-a-uuid', floorId: FLOOR_A_GROUND }), null)
  assert.equal(resolveFloorPick({ buildingId: BUILDING_A, floorId: 'floor-1' }), null)
  assert.deepEqual(resolveFloorPick({ buildingId: BUILDING_B, floorId: FLOOR_A_GROUND }), {
    buildingId: BUILDING_B,
    floorId: FLOOR_A_GROUND,
  })
})

test('zero-population floors stay unclassified and selection lookup is by floor UUID', () => {
  const zeroFloor = findFloorById(floors, FLOOR_A_ZERO)

  assert.ok(zeroFloor)
  assert.equal(getFloorDisplayRisk(zeroFloor), 'unclassified')
  assert.equal(zeroFloor.unclassified_reason, 'zero_population')
  assert.equal(findFloorById(floors, null), null)
  assert.equal(findFloorById(floors, FLOOR_B_GROUND)?.building_id, BUILDING_B)
})

test('floor label falls back to floor number when the label is blank', () => {
  assert.equal(formatFloorLabel(floor(FLOOR_A_GROUND, BUILDING_A, 0, { label: 'Ground' })), 'Ground')
  assert.equal(formatFloorLabel(floor(FLOOR_A_GROUND, BUILDING_A, 1, { label: '   ' })), 'Tầng 1')
})

import { ApiRequestError } from './api-client.ts'
import { fetchAllFloorResults, fetchBuildingFloorStates } from './floor-results.ts'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const thresholds = {
  version: 'risk-v1',
  source: 'project_default',
  risk_low_max: 0.05,
  risk_medium_max: 0.15,
}

const apiFloor = floor(FLOOR_A_GROUND, BUILDING_A, 0, { population: 12, infected: 1, susceptible: 11 })

test('fetchAllFloorResults merges every API page and keeps the time-step snapshot', async () => {
  const originalFetch = globalThis.fetch
  const requested: string[] = []
  globalThis.fetch = (async (input: URL | RequestInfo) => {
    const url = String(input)
    requested.push(url)
    const page = new URL(url, 'http://localhost').searchParams.get('page')
    if (page === '1') {
      return jsonResponse({
        simulation_id: 'simulation-a',
        time_step: 1,
        time: 0.1,
        thresholds,
        data: [apiFloor],
        pagination: { page: 1, page_size: 500, total: 2, total_pages: 2 },
      })
    }
    return jsonResponse({
      simulation_id: 'simulation-a',
      time_step: 1,
      time: 0.1,
      thresholds,
      data: [floor(FLOOR_A_UPPER, BUILDING_A, 1, { population: 8 })],
      pagination: { page: 2, page_size: 500, total: 2, total_pages: 2 },
    })
  }) as typeof fetch

  try {
    const result = await fetchAllFloorResults('simulation-a', 1)
    assert.equal(requested.length, 2)
    assert.equal(result.data.length, 2)
    assert.equal(result.time_step, 1)
    assert.equal(result.time, 0.1)
    assert.deepEqual(result.data.map((item) => item.floor_id), [FLOOR_A_GROUND, FLOOR_A_UPPER])
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('fetchAllFloorResults rejects an incomplete page set instead of showing partial data', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = (async () =>
    jsonResponse({
      simulation_id: 'simulation-a',
      time_step: 0,
      time: 0,
      thresholds,
      data: [apiFloor],
      pagination: { page: 1, page_size: 500, total: 3, total_pages: 1 },
    })) as typeof fetch

  try {
    await assert.rejects(fetchAllFloorResults('simulation-a', 0), /Không tải đủ các trang floor results/)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('fetchBuildingFloorStates checks building/time-step consistency and surfaces API errors', async () => {
  const originalFetch = globalThis.fetch
  let requestedUrl = ''
  globalThis.fetch = (async (input: URL | RequestInfo) => {
    requestedUrl = String(input)
    return jsonResponse({
      simulation_id: 'simulation-a',
      time_step: 2,
      time: 0.2,
      building_id: BUILDING_A,
      region_id: 'region-a',
      thresholds,
      population: 12,
      susceptible: 11,
      infected: 1,
      recovered: 0,
      infection_ratio: 1 / 12,
      risk_level: 'medium',
      unclassified_reason: null,
      floor_count: 1,
      data: [apiFloor],
    })
  }) as typeof fetch

  try {
    const states = await fetchBuildingFloorStates('simulation-a', BUILDING_A, 2)
    assert.ok(requestedUrl.includes(`/api/v1/simulations/simulation-a/buildings/${BUILDING_A}/floor-states?`))
    assert.ok(requestedUrl.includes('time_step=2'))
    assert.equal(states.risk_level, 'medium')
    assert.equal(states.data[0].floor_id, FLOOR_A_GROUND)
  } finally {
    globalThis.fetch = originalFetch
  }

  globalThis.fetch = (async () =>
    jsonResponse({
      simulation_id: 'simulation-a',
      time_step: 2,
      time: 0.2,
      building_id: BUILDING_A,
      region_id: 'region-a',
      thresholds,
      population: 12,
      susceptible: 11,
      infected: 1,
      recovered: 0,
      infection_ratio: 1 / 12,
      risk_level: 'medium',
      unclassified_reason: null,
      floor_count: 2,
      data: [apiFloor],
    })) as typeof fetch
  try {
    await assert.rejects(
      fetchBuildingFloorStates('simulation-a', BUILDING_A, 2),
      /không khớp simulation\/building\/time step/,
    )
  } finally {
    globalThis.fetch = originalFetch
  }

  globalThis.fetch = (async () =>
    jsonResponse({ error: 'simulation_not_floor_mode' }, 409)) as typeof fetch
  try {
    await assert.rejects(
      fetchBuildingFloorStates('simulation-a', BUILDING_A, 0),
      (error: unknown) =>
        error instanceof ApiRequestError &&
        error.status === 409 &&
        error.message === 'simulation_not_floor_mode',
    )
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('demo floor palette uses documented ratios and keeps zero-population unclassified', () => {
  assert.equal(getFloorDemoColor(floor(FLOOR_A_GROUND, BUILDING_A, 0, { population: 0, infection_ratio: null })), 'unclassified')
  assert.equal(getFloorDemoColor(floor(FLOOR_A_GROUND, BUILDING_A, 0, { infection_ratio: 0 })), 'green')
  assert.equal(getFloorDemoColor(floor(FLOOR_A_GROUND, BUILDING_A, 0, { infection_ratio: 0.0499 })), 'yellow')
  assert.equal(getFloorDemoColor(floor(FLOOR_A_GROUND, BUILDING_A, 0, { infection_ratio: 0.05 })), 'orange')
  assert.equal(getFloorDemoColor(floor(FLOOR_A_GROUND, BUILDING_A, 0, { infection_ratio: 0.1499 })), 'orange')
  assert.equal(getFloorDemoColor(floor(FLOOR_A_GROUND, BUILDING_A, 0, { infection_ratio: 0.15 })), 'red')
})

import assert from 'node:assert/strict'
import test from 'node:test'
import {
  assessFloorEligibility,
  buildFloorRunPayload,
  FloorRunError,
  mapFloorRunError,
  sortFloorsForDisplay,
  type BuildingFloorsResponse,
  type FloorEligibility,
} from './floor-run.ts'

const BUILDING = '11111111-1111-1111-1111-111111111111'
const BUILDING_B = '22222222-2222-2222-2222-222222222222'
const FLOOR_GROUND = 'aaaaaaaa-0000-0000-0000-000000000001'
const FLOOR_UPPER = 'aaaaaaaa-0000-0000-0000-000000000002'

function floorsResponse(overrides: Partial<BuildingFloorsResponse> = {}): BuildingFloorsResponse {
  return {
    data: [
      {
        floor_id: FLOOR_GROUND,
        floor_number: 0,
        kind: 'ground',
        label: 'Ground',
        population: 12,
        population_version: 1,
        verification_status: 'verified',
      },
      {
        floor_id: FLOOR_UPPER,
        floor_number: 1,
        kind: 'upper',
        label: '1',
        population: 8,
        population_version: 1,
        verification_status: 'verified',
      },
    ],
    coverage: {
      status: 'complete',
      floor_count: 2,
      populated_floor_count: 2,
      population_total: 20,
      missing_snapshot_floor_ids: [],
      unverified_floor_ids: [],
      rejected_floor_ids: [],
    },
    ...overrides,
  }
}

function eligibleBuilding(overrides: Partial<FloorEligibility> = {}): FloorEligibility {
  return {
    ...assessFloorEligibility(BUILDING, floorsResponse()),
    ...overrides,
  }
}

test('assessFloorEligibility accepts verified floors and sums the exact population', () => {
  const eligibility = assessFloorEligibility(BUILDING, floorsResponse())
  assert.equal(eligibility.eligible, true)
  assert.equal(eligibility.building_population, 20)
  assert.deepEqual(
    eligibility.floors.map((floor) => floor.floor_id),
    [FLOOR_GROUND, FLOOR_UPPER],
  )
})

test('assessFloorEligibility rejects empty floor data', () => {
  const eligibility = assessFloorEligibility(BUILDING, floorsResponse({ data: [] }))
  assert.equal(eligibility.eligible, false)
  assert.equal(eligibility.reason, 'missing_floor_data')
})

test('assessFloorEligibility rejects unverified snapshots without repairing them', () => {
  const response = floorsResponse()
  response.data[0].verification_status = 'unverified'
  response.coverage.status = 'unverified'
  response.coverage.unverified_floor_ids = [FLOOR_GROUND]
  const eligibility = assessFloorEligibility(BUILDING, response)
  assert.equal(eligibility.eligible, false)
  assert.equal(eligibility.reason, 'unverified_floor_data')
})

test('assessFloorEligibility rejects missing snapshot and rejected floors', () => {
  const missing = floorsResponse()
  missing.data[1].population = null
  missing.data[1].population_version = null
  assert.equal(assessFloorEligibility(BUILDING, missing).reason, 'missing_floor_data')

  const rejected = floorsResponse()
  rejected.coverage.rejected_floor_ids = [FLOOR_UPPER]
  assert.equal(assessFloorEligibility(BUILDING, rejected).reason, 'rejected_floor_data')
})

test('sortFloorsForDisplay orders by floor_number ascending including basements', () => {
  const sorted = sortFloorsForDisplay([
    { floor_id: 'f-2', floor_number: 1, kind: 'upper', label: '1', population: 1, population_version: 1, verification_status: 'verified' },
    { floor_id: 'f-0', floor_number: -1, kind: 'basement', label: 'B1', population: 1, population_version: 1, verification_status: 'verified' },
    { floor_id: 'f-1', floor_number: 0, kind: 'ground', label: 'Ground', population: 1, population_version: 1, verification_status: 'verified' },
  ])
  assert.deepEqual(sorted.map((floor) => floor.floor_id), ['f-0', 'f-1', 'f-2'])
})

test('buildFloorRunPayload builds the exact initialize-floor payload', () => {
  const payload = buildFloorRunPayload(
    [eligibleBuilding()],
    {
      [FLOOR_GROUND]: { infected: '1', recovered: '0' },
      [FLOOR_UPPER]: { infected: '1', recovered: '' },
    },
    'request-1',
  )
  assert.deepEqual(payload, {
    request_id: 'request-1',
    buildings: [
      {
        building_id: BUILDING,
        population: 20,
        floors: [
          { floor_id: FLOOR_GROUND, initial_infected: 1, initial_recovered: 0 },
          { floor_id: FLOOR_UPPER, initial_infected: 1, initial_recovered: 0 },
        ],
      },
    ],
  })
})

test('buildFloorRunPayload rejects empty selection, duplicates and bad request_id', () => {
  assert.throws(() => buildFloorRunPayload([], {}, 'r1'), FloorRunError)
  assert.throws(
    () => buildFloorRunPayload([eligibleBuilding(), eligibleBuilding()], {}, 'r1'),
    /Building bị chọn trùng/,
  )
  assert.throws(() => buildFloorRunPayload([eligibleBuilding()], {}, '  '), /request_id/)
})

test('buildFloorRunPayload rejects missing, negative, fractional and over-population seeds', () => {
  const missing = { [FLOOR_UPPER]: { infected: '1', recovered: '0' } }
  assert.throws(() => buildFloorRunPayload([eligibleBuilding()], missing, 'r1'), /Nhập Initial infected/)

  const negative = { [FLOOR_GROUND]: { infected: '-1', recovered: '0' }, [FLOOR_UPPER]: { infected: '1', recovered: '0' } }
  assert.throws(() => buildFloorRunPayload([eligibleBuilding()], negative, 'r1'), /số nguyên không âm/)

  const fractional = { [FLOOR_GROUND]: { infected: '0.5', recovered: '0' }, [FLOOR_UPPER]: { infected: '1', recovered: '0' } }
  assert.throws(() => buildFloorRunPayload([eligibleBuilding()], fractional, 'r1'), /số nguyên không âm/)

  const over = { [FLOOR_GROUND]: { infected: '12', recovered: '1' }, [FLOOR_UPPER]: { infected: '1', recovered: '0' } }
  assert.throws(() => buildFloorRunPayload([eligibleBuilding()], over, 'r1'), /vượt quá dân số tầng/)
})

test('buildFloorRunPayload rejects exceeding seeds on any floor and keeps population exact', () => {
  const twoBuildings = [
    eligibleBuilding(),
    eligibleBuilding({
      building_id: BUILDING_B,
      floors: [
        { floor_id: 'bbbbbbbb-0000-0000-0000-000000000001', floor_number: 0, kind: 'ground', label: 'Ground', population: 9, population_version: 1, verification_status: 'verified' },
        { floor_id: 'bbbbbbbb-0000-0000-0000-000000000002', floor_number: 1, kind: 'upper', label: '1', population: 5, population_version: 1, verification_status: 'verified' },
      ],
    }),
  ]
  const payload = buildFloorRunPayload(
    twoBuildings,
    {
      [FLOOR_GROUND]: { infected: '2', recovered: '0' },
      [FLOOR_UPPER]: { infected: '0', recovered: '0' },
      'bbbbbbbb-0000-0000-0000-000000000001': { infected: '0', recovered: '0' },
      'bbbbbbbb-0000-0000-0000-000000000002': { infected: '1', recovered: '0' },
    },
    'r1',
  )
  assert.equal(payload.buildings[0].population, 20)
  assert.equal(payload.buildings[1].population, 14)
})

test('mapFloorRunError maps backend reason codes to actionable Vietnamese messages', () => {
  const cases: Array<[string, RegExp]> = [
    ['building 5e372bf2-… is not eligible for floor mode: missing_floor_data', /missing_floor_data/],
    ['… unverified_floor_data …', /unverified_floor_data/],
    ['… rejected_floor_data …', /rejected_floor_data/],
    ['… floor_population_mismatch …', /floor_population_mismatch/],
    ['building b is missing floor declaration: f1', /nạp lại danh sách tầng/],
    ['floor f1 does not belong to building b', /không thuộc building/],
    ['… neither verified real data nor a run-scoped synthetic fixture', /verify trước khi tạo run/],
    ['{"error":"buildings must contain at least one item"}', /ít nhất một building/],
  ]
  for (const [raw, expected] of cases) {
    assert.match(mapFloorRunError(new Error(raw)), expected)
  }
})

test('mapFloorRunError passes through unknown messages and FloorRunError untouched', () => {
  assert.equal(mapFloorRunError(new FloorRunError('Lỗi riêng')), 'Lỗi riêng')
  assert.equal(mapFloorRunError('network down'), 'network down')
  assert.equal(mapFloorRunError(new Error('API request failed with status 500')), 'API request failed with status 500')
})

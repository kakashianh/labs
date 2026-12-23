import assert from 'node:assert/strict'
import test from 'node:test'
import {
  findFloorById,
  formatFloorLabel,
  getFloorDisplayRisk,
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

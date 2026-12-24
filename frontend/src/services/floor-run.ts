import { getJson, postJson } from './api-client.ts'

// Types mirror backend/openapi/openapi.json (FloorListResponse, InitializeFloorSirRequest).
// Population of a floor is read-only provenance data: it always comes from the latest
// population snapshot reported by the API and is never editable or inferred in the UI.

export interface BuildingFloorSnapshot {
  floor_id: string
  floor_number: number
  kind: string
  label: string
  population: number | null
  population_version: number | null
  verification_status: 'unverified' | 'verified' | 'rejected' | null
}

export interface BuildingFloorsCoverage {
  status: 'missing' | 'partial' | 'rejected' | 'unverified' | 'complete'
  floor_count: number
  populated_floor_count: number
  population_total: number
  missing_snapshot_floor_ids: string[]
  unverified_floor_ids: string[]
  rejected_floor_ids: string[]
}

export interface BuildingFloorsResponse {
  data: BuildingFloorSnapshot[]
  coverage: BuildingFloorsCoverage
}

export interface FloorSeedDraft {
  infected: string
  recovered: string
}

export interface FloorEligibility {
  building_id: string
  eligible: boolean
  /** Floors sorted for display: ascending floor_number (basement first). */
  floors: BuildingFloorSnapshot[]
  building_population: number
  reason: string | null
}

export interface InitializeFloorRunResponse {
  simulation_id: string
  status: string
  simulation_mode: 'floor'
  population_source: string
  idempotent_replay: boolean
}

export interface InitializeFloorPayload {
  request_id: string
  buildings: Array<{
    building_id: string
    population: number
    floors: Array<{ floor_id: string; initial_infected: number; initial_recovered: number }>
  }>
}

export class FloorRunError extends Error {
  public readonly reason?: string

  constructor(message: string, reason?: string) {
    super(message)
    this.name = 'FloorRunError'
    this.reason = reason
  }
}

/** Sort floors for display: ascending floor_number (basement < ground < upper < mezzanine). */
export function sortFloorsForDisplay(floors: BuildingFloorSnapshot[]): BuildingFloorSnapshot[] {
  return [...floors].sort((a, b) => a.floor_number - b.floor_number)
}

/**
 * Decide whether a building can join a floor-mode run, strictly from the API data.
 * Never fills in or repairs anything: a building without a verified latest snapshot
 * for every floor is reported with a reason instead.
 */
export function assessFloorEligibility(
  building_id: string,
  response: BuildingFloorsResponse,
): FloorEligibility {
  const floors = sortFloorsForDisplay(response.data)

  if (floors.length === 0) {
    return { building_id, eligible: false, floors: [], building_population: 0, reason: 'missing_floor_data' }
  }

  const missing = floors.some((floor) => floor.population === null || floor.population_version === null)
  const unverified = floors.some((floor) => floor.verification_status !== 'verified')
  const rejected = response.coverage.rejected_floor_ids.length > 0

  if (rejected) {
    return { building_id, eligible: false, floors, building_population: 0, reason: 'rejected_floor_data' }
  }
  if (missing) {
    return { building_id, eligible: false, floors, building_population: 0, reason: 'missing_floor_data' }
  }
  if (unverified) {
    return { building_id, eligible: false, floors, building_population: 0, reason: 'unverified_floor_data' }
  }

  const building_population = floors.reduce((total, floor) => total + (floor.population ?? 0), 0)
  if (building_population <= 0) {
    return { building_id, eligible: false, floors, building_population, reason: 'floor_population_mismatch' }
  }

  return { building_id, eligible: true, floors, building_population, reason: null }
}

export function formatCount(value: number): string {
  return new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 0 }).format(value)
}

/**
 * Build the exact `POST /api/v1/simulations/initialize-floor` payload from
 * eligibility results (which carry the read-only snapshot populations) and the
 * per-floor seed drafts typed by the user.
 *
 * Throws FloorRunError with an actionable Vietnamese message on any invalid input;
 * the backend stays the final source of truth and re-validates everything.
 */
export function buildFloorRunPayload(
  eligibleBuildings: FloorEligibility[],
  seeds: Record<string, FloorSeedDraft>,
  requestId: string,
): InitializeFloorPayload {
  if (!requestId.trim()) throw new FloorRunError('request_id không được để trống.', 'invalid_request')
  if (eligibleBuildings.length === 0) {
    throw new FloorRunError('Chọn ít nhất một building có floor data để tạo run floor.', 'missing_floor_data')
  }
  if (eligibleBuildings.length > 500) {
    throw new FloorRunError('Floor mode hiện hỗ trợ tối đa 500 building trong một run.', 'too_many_buildings')
  }

  const seenBuildings = new Set<string>()
  for (const building of eligibleBuildings) {
    if (seenBuildings.has(building.building_id)) {
      throw new FloorRunError(`Building bị chọn trùng: ${building.building_id}`, 'duplicate_building')
    }
    seenBuildings.add(building.building_id)
  }

  const buildings = eligibleBuildings.map((building) => {
    if (building.floors.length === 0) {
      throw new FloorRunError(`Building ${building.building_id} chưa có tầng nào được khai báo.`, 'missing_floor_data')
    }

    const seenFloors = new Set<string>()
    let population = 0
    const floors = building.floors.map((floor) => {
      if (seenFloors.has(floor.floor_id)) {
        throw new FloorRunError(`Floor bị khai báo trùng trong building ${building.building_id}: ${floor.floor_id}`, 'duplicate_floor')
      }
      seenFloors.add(floor.floor_id)

      const draft = seeds[floor.floor_id] ?? { infected: '', recovered: '0' }
      const initial_infected = draft.infected.trim() === '' ? Number.NaN : Number(draft.infected)
      const initial_recovered = draft.recovered.trim() === '' ? 0 : Number(draft.recovered)

      if (![initial_infected, initial_recovered].every(Number.isFinite)) {
        throw new FloorRunError(`Nhập Initial infected cho tầng ${floor.label} (building ${shortId(building.building_id)}).`, 'invalid_seed')
      }
      if (!Number.isInteger(initial_infected) || !Number.isInteger(initial_recovered) || initial_infected < 0 || initial_recovered < 0) {
        throw new FloorRunError(`Seed của tầng ${floor.label} (building ${shortId(building.building_id)}) phải là số nguyên không âm.`, 'invalid_seed')
      }

      const floorPopulation = floor.population
      if (floorPopulation === null) {
        throw new FloorRunError(`Tầng ${floor.label} (building ${shortId(building.building_id)}) chưa có population snapshot.`, 'missing_floor_data')
      }
      if (initial_infected + initial_recovered > floorPopulation) {
        throw new FloorRunError(
          `Initial infected + recovered (${formatCount(initial_infected + initial_recovered)}) vượt quá dân số tầng (${formatCount(floorPopulation)}) — tầng ${floor.label}, building ${shortId(building.building_id)}.`,
          'seed_exceeds_population',
        )
      }

      population += floorPopulation
      return { floor_id: floor.floor_id, initial_infected, initial_recovered }
    })

    return { building_id: building.building_id, population, floors }
  })

  return { request_id: requestId, buildings }
}

function shortId(id: string): string {
  return id.length > 8 ? `${id.slice(0, 8)}…` : id
}

/**
 * Map backend/plain errors to actionable Vietnamese messages. Backend error bodies:
 *   {"error":"building <id> is not eligible for floor mode: missing_floor_data"}
 *   {"error":"building <id> is missing floor declaration: <floor_id>"}
 */
export function mapFloorRunError(error: unknown): string {
  if (error instanceof FloorRunError) return error.message
  const raw = error instanceof Error ? error.message : String(error)

  const patterns: Array<[RegExp, string]> = [
    [/missing_floor_data/i, 'Building chưa có dữ liệu tầng (missing_floor_data). Hãy nhập và verify population tầng trước.'],
    [/unverified_floor_data/i, 'Snapshot dân số tầng chưa được verify (unverified_floor_data). Hãy verify snapshot trước khi tạo run.'],
    [/rejected_floor_data/i, 'Có tầng bị reject dữ liệu (rejected_floor_data). Cần nhập lại population và verify.'],
    [/floor_population_mismatch/i, 'Tổng population các tầng không khớp population building (floor_population_mismatch). Sửa dữ liệu tầng trước.'],
    [/is missing floor declaration/i, 'Thiếu khai báo tầng so với dữ liệu trong DB — nạp lại danh sách tầng rồi thử lại.'],
    [/does not belong to building/i, 'Floor không thuộc building — nạp lại danh sách tầng rồi thử lại.'],
    [/neither verified real data nor a run-scoped synthetic fixture/i, 'Snapshot mới nhất của một tầng chưa verified — hãy verify trước khi tạo run.'],
    [/must contain at least one item/i, 'Chọn ít nhất một building có floor data.'],
    [/must declare at least one floor/i, 'Một building phải khai báo ít nhất một tầng.'],
    [/initial_infected/i, 'Seed theo tầng không hợp lệ: mỗi tầng cần Initial infected nguyên không âm và I+R ≤ dân số tầng.'],
  ]

  for (const [pattern, message] of patterns) {
    if (pattern.test(raw)) return message
  }
  return raw
}

export async function fetchBuildingFloors(buildingId: string, signal?: AbortSignal): Promise<BuildingFloorsResponse> {
  return getJson<BuildingFloorsResponse>(
    `/api/v1/buildings/${encodeURIComponent(buildingId)}/floors`,
    signal,
  )
}

export async function initializeFloorRun(
  payload: InitializeFloorPayload,
  signal?: AbortSignal,
): Promise<InitializeFloorRunResponse> {
  return postJson<InitializeFloorPayload, InitializeFloorRunResponse>(
    '/api/v1/simulations/initialize-floor',
    payload,
    signal,
  )
}

export interface FloorRunResponse {
  simulation_id: string
  status: string
  time_step_count: number
}

export async function runFloorSimulation(
  simulationId: string,
  config: { beta: number; gamma: number; dt: number; steps: number },
  signal?: AbortSignal,
): Promise<FloorRunResponse> {
  // Floor mode ignores radius_m (no adjacency); the backend still validates its range.
  const run = await postJson<Record<string, number>, FloorRunResponse>(
    `/api/v1/simulations/${encodeURIComponent(simulationId)}/run`,
    { radius_m: 100, ...config },
    signal,
  )
  if (run.simulation_id !== simulationId) {
    throw new FloorRunError('Backend trả về simulation_id không khớp sau khi chạy run.', 'run_mismatch')
  }
  if (run.status !== 'completed') {
    throw new FloorRunError(`Simulation chưa hoàn tất (status: ${run.status}).`, 'run_not_completed')
  }
  return run
}

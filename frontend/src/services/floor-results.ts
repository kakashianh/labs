import { getJson } from './api-client.ts'
import type {
  SpatialPagination,
  SpatialRiskLevel,
  SpatialRiskThresholds,
} from './spatial-simulation.ts'

export interface FloorResultItem {
  floor_id: string
  building_id: string
  region_id: string
  floor_number: number
  kind: string
  label: string
  elevation_m: number | null
  floor_area_m2: number | null
  population: number
  susceptible: number
  infected: number
  recovered: number
  infection_ratio: number | null
  risk_level: SpatialRiskLevel
  unclassified_reason: string | null
  population_snapshot_id: string
  population_version: number
  verification_status: string
}

export interface FloorResultsPage {
  simulation_id: string
  time_step: number
  time: number
  thresholds: SpatialRiskThresholds
  data: FloorResultItem[]
  pagination: SpatialPagination
}

export interface FloorResultsData {
  simulation_id: string
  time_step: number
  time: number
  thresholds: SpatialRiskThresholds
  data: FloorResultItem[]
}

export interface BuildingFloorStates {
  simulation_id: string
  time_step: number
  time: number
  building_id: string
  region_id: string
  thresholds: SpatialRiskThresholds
  population: number
  susceptible: number
  infected: number
  recovered: number
  infection_ratio: number | null
  risk_level: SpatialRiskLevel
  unclassified_reason: string | null
  floor_count: number
  data: FloorResultItem[]
}

export interface FloorBuildingGroup {
  buildingId: string
  floorCount: number
  population: number
  infected: number
  floors: FloorResultItem[]
}

export interface FloorPick {
  buildingId: string
  floorId: string
}

export interface PickedProperties {
  buildingId?: unknown
  floorId?: unknown
}

const PAGE_SIZE = 500
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

function floorPath(
  simulationId: string,
  timeStep: number,
  page: number,
  buildingId?: string,
): string {
  const params = new URLSearchParams({
    time_step: String(timeStep),
    page: String(page),
    page_size: String(PAGE_SIZE),
  })
  if (buildingId) params.set('building_id', buildingId)
  return `/api/v1/simulations/${encodeURIComponent(simulationId)}/floors?${params.toString()}`
}

export async function fetchFloorResultsPage(
  simulationId: string,
  timeStep: number,
  page: number,
  signal?: AbortSignal,
): Promise<FloorResultsPage> {
  return getJson<FloorResultsPage>(floorPath(simulationId, timeStep, page), signal)
}

/** Loads every page of floor results for one simulation time step. */
export async function fetchAllFloorResults(
  simulationId: string,
  timeStep: number,
  signal?: AbortSignal,
): Promise<FloorResultsData> {
  const first = await fetchFloorResultsPage(simulationId, timeStep, 1, signal)
  const pages = await Promise.all(
    Array.from({ length: Math.max(0, first.pagination.total_pages - 1) }, (_, index) =>
      fetchFloorResultsPage(simulationId, timeStep, index + 2, signal),
    ),
  )
  const data = [...first.data, ...pages.flatMap((item) => item.data)]
  if (data.length !== first.pagination.total) {
    throw new Error('Không tải đủ các trang floor results.')
  }
  if (first.simulation_id !== simulationId || first.time_step !== timeStep) {
    throw new Error('Backend trả về floor results không khớp simulation/time step đang chọn.')
  }
  return {
    simulation_id: first.simulation_id,
    time_step: first.time_step,
    time: first.time,
    thresholds: first.thresholds,
    data,
  }
}

export async function fetchBuildingFloorStates(
  simulationId: string,
  buildingId: string,
  timeStep: number,
  signal?: AbortSignal,
): Promise<BuildingFloorStates> {
  const params = new URLSearchParams({ time_step: String(timeStep) })
  const states = await getJson<BuildingFloorStates>(
    `/api/v1/simulations/${encodeURIComponent(simulationId)}/buildings/${encodeURIComponent(buildingId)}/floor-states?${params.toString()}`,
    signal,
  )
  if (
    states.simulation_id !== simulationId ||
    states.building_id !== buildingId ||
    states.time_step !== timeStep ||
    states.floor_count !== states.data.length
  ) {
    throw new Error('Backend trả về floor states không khớp simulation/building/time step đang chọn.')
  }
  return states
}

/** Groups floor rows by building and sorts buildings by UUID for a stable selector. */
export function groupFloorResultsByBuilding(floors: FloorResultItem[]): FloorBuildingGroup[] {
  const groups = new Map<string, FloorBuildingGroup>()
  for (const floor of floors) {
    const existing = groups.get(floor.building_id)
    if (existing) {
      existing.floorCount += 1
      existing.population += floor.population
      existing.infected += floor.infected
      existing.floors.push(floor)
    } else {
      groups.set(floor.building_id, {
        buildingId: floor.building_id,
        floorCount: 1,
        population: floor.population,
        infected: floor.infected,
        floors: [floor],
      })
    }
  }
  return [...groups.values()]
    .map((group) => ({
      ...group,
      floors: [...group.floors].sort(
        (left, right) =>
          left.floor_number - right.floor_number || left.floor_id.localeCompare(right.floor_id),
      ),
    }))
    .sort((left, right) => left.buildingId.localeCompare(right.buildingId))
}

/** Orders floors from the top level down for a stacked fallback display. */
export function sortFloorsForStack(floors: FloorResultItem[]): FloorResultItem[] {
  return [...floors].sort(
    (left, right) =>
      right.floor_number - left.floor_number || left.floor_id.localeCompare(right.floor_id),
  )
}

/** Keeps a valid selected floor; otherwise defaults to the lowest floor number. */
export function pickDefaultFloorId(
  floors: FloorResultItem[],
  currentFloorId: string | null,
): string | null {
  if (currentFloorId && floors.some((floor) => floor.floor_id === currentFloorId)) {
    return currentFloorId
  }
  if (floors.length === 0) return null
  const sorted = [...floors].sort(
    (left, right) =>
      left.floor_number - right.floor_number || left.floor_id.localeCompare(right.floor_id),
  )
  return sorted[0].floor_id
}

/** Validates both picked ids so a floor overlay click resolves the right building/floor. */
export function resolveFloorPick(properties: PickedProperties): FloorPick | null {
  const { buildingId, floorId } = properties
  if (
    typeof buildingId !== 'string' ||
    typeof floorId !== 'string' ||
    !UUID_PATTERN.test(buildingId) ||
    !UUID_PATTERN.test(floorId)
  ) {
    return null
  }
  return { buildingId, floorId }
}

export function findFloorById(floors: FloorResultItem[], floorId: string | null): FloorResultItem | null {
  if (!floorId) return null
  return floors.find((floor) => floor.floor_id === floorId) ?? null
}

export function formatFloorLabel(floor: FloorResultItem): string {
  const label = floor.label.trim()
  return label.length > 0 ? label : `Tầng ${floor.floor_number}`
}

/** Demo-only visual palette; these are not epidemiological or clinical thresholds. */
export type FloorDemoColor = 'unclassified' | 'green' | 'yellow' | 'orange' | 'red'

export function getFloorDemoColor(floor: Pick<FloorResultItem, 'population' | 'infection_ratio'>): FloorDemoColor {
  const ratio = floor.infection_ratio
  if (floor.population <= 0 || ratio === null || !Number.isFinite(ratio)) return 'unclassified'
  if (ratio <= 0) return 'green'
  if (ratio < 0.05) return 'yellow'
  if (ratio < 0.15) return 'orange'
  return 'red'
}

export function getFloorDisplayRisk(floor: FloorResultItem): SpatialRiskLevel {
  if (floor.population <= 0 || floor.risk_level === 'unclassified') return 'unclassified'
  return floor.risk_level
}

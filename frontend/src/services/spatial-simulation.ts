import { getJson } from './api-client.ts'

export interface SpatialSimulationSummary {
  simulation_id: string
  status: string
  simulation_mode: 'building' | 'floor'
  population_source: string
  eligible_building_count: number
  excluded_building_count: number
  result_point_count: number
  time_step_count: number
  completed_at: string | null
}

export interface SpatialResultsPage {
  simulation_id: string
  time_step: number
  time: number
  data: SpatialBuildingResult[]
  pagination: SpatialPagination
}

export interface SpatialBuildingResult {
  building_id: string
  region_id: string
  population: number
  susceptible: number
  infected: number
  recovered: number
}

export interface SpatialSirAggregate {
  simulation_id: string
  time_step: number
  time: number
  building_count: number
  population: number
  susceptible: number
  infected: number
  recovered: number
}

export interface SpatialRiskBucket {
  risk_level: SpatialRiskLevel
  building_count: number
  population: number
  infected: number
  infection_ratio: number | null
}

export interface SpatialRegionRiskAggregate {
  region_id: string
  total_building_count: number
  classified_building_count: number
  unclassified_building_count: number
  population: number
  infected: number
  infection_ratio: number | null
  buckets: SpatialRiskBucket[]
}

export interface SpatialRiskAggregate {
  simulation_id: string
  time_step: number
  thresholds: SpatialRiskThresholds
  data: SpatialRegionRiskAggregate[]
}

export interface SpatialRiskThresholds {
  version: string
  source: string
  risk_low_max: number
  risk_medium_max: number
}

export type SpatialRiskLevel = 'low' | 'medium' | 'high' | 'unclassified'

export interface SpatialBuildingRisk {
  building_id: string
  region_id: string
  population: number | null
  infected: number
  infection_ratio: number | null
  risk_level: SpatialRiskLevel
  unclassified_reason: string | null
}

export interface SpatialRiskPage {
  simulation_id: string
  time_step: number
  thresholds: SpatialRiskThresholds
  data: SpatialBuildingRisk[]
  pagination: SpatialPagination
}

export interface SpatialPagination {
  page: number
  page_size: number
  total: number
  total_pages: number
}

export interface SpatialHotspot {
  cluster_id: string
  simulation_id: string
  time_step: number
  region_id: string
  member_count: number
  population_total: number
  infected_total: number
  infection_ratio: number
  risk_level: SpatialRiskLevel
  building_ids: string[]
  geometry: {
    type: 'MultiPolygon'
    coordinates: number[][][][]
  }
}

export interface SpatialHotspotsResponse {
  simulation_id: string
  time_step: number
  region_id: string | null
  configuration: {
    algorithm: string
    algorithm_version: string
    minimum_risk_level: 'medium' | 'high'
    risk_thresholds: SpatialRiskThresholds
    radius_m: number
    include_singletons: boolean
  }
  hotspot_count: number
  hotspots: SpatialHotspot[]
}

export interface SimulationAdjacencyEdge {
  building_a_id: string
  building_b_id: string
  distance_m: number
}

export interface SimulationAdjacency {
  simulation_id: string
  radius_m: number
  building_count: number
  edge_count: number
  excluded_invalid_geometry_count: number
  edges: SimulationAdjacencyEdge[]
}

export interface SpatialBuildingView {
  building_id: string
  region_id: string
  result: SpatialBuildingResult | null
  risk: SpatialBuildingRisk
}

export interface SpatialSimulationFrame {
  summary: SpatialSimulationSummary
  time_step: number
  time: number
  thresholds: SpatialRiskThresholds
  aggregate: SpatialSirAggregate
  riskAggregate: SpatialRiskAggregate
  buildings: SpatialBuildingView[]
  hotspots: SpatialHotspot[]
}

const PAGE_SIZE = 500

function queryPath(
  simulationId: string,
  endpoint: 'results' | 'risk-results' | 'hotspots',
  timeStep: number,
  page?: number,
): string {
  const params = new URLSearchParams({ time_step: String(timeStep) })
  if (page !== undefined) {
    params.set('page', String(page))
    params.set('page_size', String(PAGE_SIZE))
  }
  return `/api/v1/simulations/${encodeURIComponent(simulationId)}/${endpoint}?${params.toString()}`
}

async function fetchAllResultPages(
  simulationId: string,
  timeStep: number,
  signal?: AbortSignal,
): Promise<SpatialResultsPage> {
  const first = await getJson<SpatialResultsPage>(
    queryPath(simulationId, 'results', timeStep, 1),
    signal,
  )
  const pages = await Promise.all(
    Array.from({ length: Math.max(0, first.pagination.total_pages - 1) }, (_, index) =>
      getJson<SpatialResultsPage>(
        queryPath(simulationId, 'results', timeStep, index + 2),
        signal,
      ),
    ),
  )
  const data = [...first.data, ...pages.flatMap((page) => page.data)]
  if (data.length !== first.pagination.total) {
    throw new Error('Không tải đủ các trang spatial building results.')
  }
  return { ...first, data }
}

async function fetchAllRiskPages(
  simulationId: string,
  timeStep: number,
  signal?: AbortSignal,
): Promise<SpatialRiskPage> {
  const first = await getJson<SpatialRiskPage>(
    queryPath(simulationId, 'risk-results', timeStep, 1),
    signal,
  )
  const pages = await Promise.all(
    Array.from({ length: Math.max(0, first.pagination.total_pages - 1) }, (_, index) =>
      getJson<SpatialRiskPage>(
        queryPath(simulationId, 'risk-results', timeStep, index + 2),
        signal,
      ),
    ),
  )
  const data = [...first.data, ...pages.flatMap((page) => page.data)]
  if (data.length !== first.pagination.total) {
    throw new Error('Không tải đủ các trang spatial risk results.')
  }
  return { ...first, data }
}

export async function fetchSpatialSimulationSummary(
  simulationId: string,
  signal?: AbortSignal,
): Promise<SpatialSimulationSummary> {
  return getJson<SpatialSimulationSummary>(
    `/api/v1/simulations/${encodeURIComponent(simulationId)}`,
    signal,
  )
}

export async function fetchSpatialSimulationFrame(
  simulationId: string,
  timeStep: number,
  signal?: AbortSignal,
): Promise<SpatialSimulationFrame> {
  const summary = await fetchSpatialSimulationSummary(simulationId, signal)
  if (summary.status !== 'completed') {
    throw new Error(`Simulation chưa hoàn tất (status: ${summary.status}).`)
  }
  if (
    !Number.isInteger(timeStep) ||
    timeStep < 0 ||
    timeStep >= summary.time_step_count
  ) {
    throw new Error('Time step nằm ngoài phạm vi của simulation.')
  }

  const [results, risks, hotspots, aggregate, riskAggregate] = await Promise.all([
    fetchAllResultPages(simulationId, timeStep, signal),
    fetchAllRiskPages(simulationId, timeStep, signal),
    getJson<SpatialHotspotsResponse>(
      queryPath(simulationId, 'hotspots', timeStep),
      signal,
    ),
    getJson<SpatialSirAggregate>(
      `/api/v1/simulations/${encodeURIComponent(simulationId)}/aggregate?time_step=${timeStep}`,
      signal,
    ),
    getJson<SpatialRiskAggregate>(
      `/api/v1/simulations/${encodeURIComponent(simulationId)}/risk-aggregate?time_step=${timeStep}`,
      signal,
    ),
  ])

  if (
    results.simulation_id !== simulationId ||
    risks.simulation_id !== simulationId ||
    hotspots.simulation_id !== simulationId ||
    aggregate.simulation_id !== simulationId ||
    riskAggregate.simulation_id !== simulationId ||
    results.time_step !== timeStep ||
    risks.time_step !== timeStep ||
    hotspots.time_step !== timeStep ||
    aggregate.time_step !== timeStep ||
    riskAggregate.time_step !== timeStep
  ) {
    throw new Error('Backend trả về dữ liệu không khớp simulation/time step đang chọn.')
  }

  const thresholds = risks.thresholds
  const hotspotThresholds = hotspots.configuration.risk_thresholds
  if (
    thresholds.version !== hotspotThresholds.version ||
    thresholds.source !== hotspotThresholds.source ||
    thresholds.risk_low_max !== hotspotThresholds.risk_low_max ||
    thresholds.risk_medium_max !== hotspotThresholds.risk_medium_max
  ) {
    throw new Error('Risk threshold snapshot giữa risk-results và hotspots không đồng nhất.')
  }

  const buildings = mergeSpatialBuildingData(results.data, risks.data)

  return {
    summary,
    time_step: timeStep,
    time: results.time,
    thresholds,
    aggregate,
    riskAggregate,
    buildings,
    hotspots: hotspots.hotspots,
  }
}

/** P2-09: topology edges only exist for completed building-mode runs. */
export function adjacencyIsApplicable(
  summary: Pick<SpatialSimulationSummary, 'status' | 'simulation_mode'>,
): boolean {
  return summary.status === 'completed' && summary.simulation_mode === 'building'
}

/** Validates the adjacency response shape so a mismatched payload fails loudly. */
export function normalizeSimulationAdjacency(
  raw: SimulationAdjacency,
  expectedSimulationId: string,
): SimulationAdjacency {
  if (raw.simulation_id !== expectedSimulationId) {
    throw new Error('Backend trả về adjacency không khớp simulation đang chọn.')
  }
  if (!Number.isFinite(raw.radius_m) || raw.radius_m <= 0) {
    throw new Error('Backend trả về radius_m không hợp lệ cho topology.')
  }
  if (!Array.isArray(raw.edges) || raw.edge_count !== raw.edges.length) {
    throw new Error('Backend trả về số cạnh adjacency không khớp danh sách.')
  }
  for (const edge of raw.edges) {
    if (
      !edge ||
      typeof edge.building_a_id !== 'string' ||
      typeof edge.building_b_id !== 'string' ||
      !Number.isFinite(edge.distance_m) ||
      edge.building_a_id === edge.building_b_id
    ) {
      throw new Error('Backend trả về cạnh adjacency không hợp lệ.')
    }
  }
  return raw
}

export async function fetchSimulationAdjacency(
  simulationId: string,
  signal?: AbortSignal,
): Promise<SimulationAdjacency> {
  const raw = await getJson<SimulationAdjacency>(
    `/api/v1/simulations/${encodeURIComponent(simulationId)}/adjacency`,
    signal,
  )
  return normalizeSimulationAdjacency(raw, simulationId)
}

export function getBuildingDisplayRisk(
  building: SpatialBuildingView,
): SpatialRiskLevel {
  if (!building.result || building.risk.risk_level === 'unclassified') {
    return 'unclassified'
  }
  return building.risk.risk_level
}

/** Joins S/I/R values and risk classification by stable building UUID. */
export function mergeSpatialBuildingData(
  results: SpatialBuildingResult[],
  risks: SpatialBuildingRisk[],
): SpatialBuildingView[] {
  const resultsById = new Map(results.map((item) => [item.building_id, item]))
  return risks.map((risk) => ({
    building_id: risk.building_id,
    region_id: risk.region_id,
    result: resultsById.get(risk.building_id) ?? null,
    risk,
  }))
}

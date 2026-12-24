import { useEffect, useRef, useState } from 'react'
import {
  fetchAllFloorResults,
  fetchBuildingFloorStates,
  findFloorById,
  formatFloorLabel,
  getFloorDisplayRisk,
  groupFloorResultsByBuilding,
  pickDefaultFloorId,
  sortFloorsForStack,
  type BuildingFloorStates,
  type FloorResultItem,
} from '../../services/floor-results.ts'
import type { SpatialRiskLevel } from '../../services/spatial-simulation.ts'

interface FloorExplorerPanelProps {
  simulation: {
    simulationId: string
    timeStep: number
    time: number
    simulationMode: string
  }
  selectedBuildingId: string | null
  selectedFloorId: string | null
  onSelectBuilding: (buildingId: string) => void
  onSelectFloor: (buildingId: string, floorId: string) => void
  onFloorStatesChange: (states: BuildingFloorStates | null) => void
}

function formatNumber(value: number): string {
  return new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 4 }).format(value)
}

function formatRatio(ratio: number | null): string {
  return ratio === null ? 'Unclassified' : `${(ratio * 100).toFixed(2)}%`
}

function riskClass(level: SpatialRiskLevel): string {
  return `floor-risk-${level}`
}

export default function FloorExplorerPanel({
  simulation,
  selectedBuildingId,
  selectedFloorId,
  onSelectBuilding,
  onSelectFloor,
  onFloorStatesChange,
}: FloorExplorerPanelProps) {
  const [collapsed, setCollapsed] = useState(false)
  const [allFloors, setAllFloors] = useState<FloorResultItem[]>([])
  const [listLoading, setListLoading] = useState(false)
  const [listError, setListError] = useState<string | null>(null)
  const [states, setStates] = useState<BuildingFloorStates | null>(null)
  const [statesLoading, setStatesLoading] = useState(false)
  const [statesError, setStatesError] = useState<string | null>(null)
  const selectedFloorIdRef = useRef<string | null>(selectedFloorId)
  selectedFloorIdRef.current = selectedFloorId

  const { simulationId, timeStep, simulationMode } = simulation
  const isFloorMode = simulationMode === 'floor'
  const groups = groupFloorResultsByBuilding(allFloors)
  const activeBuildingId =
    selectedBuildingId && groups.some((group) => group.buildingId === selectedBuildingId)
      ? selectedBuildingId
      : null
  const selectedFloor = states
    ? findFloorById(states.data, selectedFloorId)
    : findFloorById(allFloors, selectedFloorId)
  const selectedFloorRisk = selectedFloor ? getFloorDisplayRisk(selectedFloor) : 'unclassified'

  useEffect(() => {
    setStates(null)
    setStatesError(null)
    onFloorStatesChange(null)
    if (!isFloorMode) {
      setAllFloors([])
      setListError(null)
      setListLoading(false)
      return
    }

    const controller = new AbortController()
    setAllFloors([])
    setListLoading(true)
    setListError(null)
    void fetchAllFloorResults(simulationId, timeStep, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return
        setAllFloors(result.data)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        if (error instanceof Error && error.name === 'AbortError') return
        setAllFloors([])
        setListError(error instanceof Error ? error.message : 'Không thể tải floor results.')
      })
      .finally(() => {
        if (!controller.signal.aborted) setListLoading(false)
      })

    return () => controller.abort()
  }, [simulationId, timeStep, isFloorMode, onFloorStatesChange])

  useEffect(() => {
    if (!isFloorMode || !activeBuildingId) {
      setStates(null)
      setStatesError(null)
      setStatesLoading(false)
      onFloorStatesChange(null)
      return
    }

    const controller = new AbortController()
    setStates(null)
    setStatesError(null)
    setStatesLoading(true)
    onFloorStatesChange(null)
    void fetchBuildingFloorStates(simulationId, activeBuildingId, timeStep, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return
        setStates(result)
        onFloorStatesChange(result)
        const nextFloorId = pickDefaultFloorId(result.data, selectedFloorIdRef.current)
        if (nextFloorId && nextFloorId !== selectedFloorIdRef.current) {
          onSelectFloor(activeBuildingId, nextFloorId)
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        if (error instanceof Error && error.name === 'AbortError') return
        setStates(null)
        onFloorStatesChange(null)
        setStatesError(error instanceof Error ? error.message : 'Không thể tải floor states.')
      })
      .finally(() => {
        if (!controller.signal.aborted) setStatesLoading(false)
      })

    return () => controller.abort()
  }, [simulationId, timeStep, isFloorMode, activeBuildingId, onFloorStatesChange, onSelectFloor])

  const stackFloors = states ? sortFloorsForStack(states.data) : []

  return (
    <aside
      className={`floor-explorer-panel${collapsed ? ' is-collapsed' : ''}`}
      aria-label="Floor-level SIR explorer"
      onPointerDown={(event) => event.stopPropagation()}
      onClick={(event) => event.stopPropagation()}
    >
      <header className="spatial-panel-header">
        <div>
          <p className="spatial-eyebrow">P3-02E · FLOOR EXPLORER</p>
          <h2>Floor SIR · theo tầng</h2>
        </div>
        <div className="spatial-panel-header-actions">
          <span className="spatial-status">{isFloorMode ? 'floor mode' : simulationMode}</span>
          <button
            type="button"
            className="spatial-panel-toggle"
            aria-expanded={!collapsed}
            aria-label={collapsed ? 'Hiện Floor Explorer' : 'Ẩn Floor Explorer'}
            onClick={() => setCollapsed((value) => !value)}
          >
            {collapsed ? 'Hiện' : 'Ẩn'}
          </button>
        </div>
      </header>

      {!collapsed && (
        <div className="floor-explorer-body">
          {!isFloorMode && (
            <p className="floor-explorer-note">
              Run này ở chế độ building. Floor results chỉ có khi run được tạo bằng
              <code> initialize-floor</code> (simulation_mode = floor).
            </p>
          )}

          {isFloorMode && (
            <>
              <p className="floor-explorer-context">
                Step {timeStep} · t = {formatNumber(simulation.time)} · {simulationId}
              </p>

              <section className="floor-demo-legend" aria-label="Chú giải màu tầng trong demo">
                <strong>Màu 3D theo I/N · ngưỡng demo</strong>
                <span><i className="floor-demo-swatch is-green" /> 0% · không có ca nhiễm</span>
                <span><i className="floor-demo-swatch is-yellow" /> trên 0% đến dưới 5%</span>
                <span><i className="floor-demo-swatch is-orange" /> 5% đến dưới 15%</span>
                <span><i className="floor-demo-swatch is-red" /> từ 15% trở lên</span>
                <span><i className="floor-demo-swatch is-unclassified" /> N = 0 / không phân loại</span>
                <p>Khối tầng là hình học sơ đồ, 3 m/tầng chỉ là ước lượng hiển thị; màu không phải ngưỡng y tế.</p>
              </section>

              {listLoading && <p className="spatial-loading">Đang tải danh sách tầng…</p>}
              {listError && (
                <p className="spatial-error" role="alert">
                  {listError}
                </p>
              )}

              {!listLoading && !listError && (
                <label className="spatial-field">
                  <span>Công trình ({groups.length} có floor results)</span>
                  <select
                    value={activeBuildingId ?? ''}
                    disabled={groups.length === 0}
                    onChange={(event) => {
                      const next = event.currentTarget.value
                      if (next) onSelectBuilding(next)
                    }}
                  >
                    <option value="">
                      {groups.length === 0
                        ? 'Không có công trình trong run'
                        : 'Chọn công trình để xem theo tầng'}
                    </option>
                    {groups.map((group) => (
                      <option key={group.buildingId} value={group.buildingId}>
                        {group.buildingId.slice(0, 8)}… · {group.floorCount} tầng · N{' '}
                        {formatNumber(group.population)}
                      </option>
                    ))}
                  </select>
                </label>
              )}

              {selectedBuildingId && !activeBuildingId && groups.length > 0 && (
                <p className="floor-explorer-note">
                  Công trình đang chọn <code>{selectedBuildingId.slice(0, 8)}…</code> không có
                  floor results trong run này.
                </p>
              )}

              {statesLoading && (
                <p className="spatial-loading" aria-live="polite">
                  Đang tải population/SIR/risk theo tầng…
                </p>
              )}
              {statesError && (
                <p className="spatial-error" role="alert">
                  {statesError}
                </p>
              )}

              {states && (
                <>
                  <section className="floor-building-summary" aria-label="Tổng hợp công trình">
                    <header>
                      <div>
                        <p className="floor-summary-label">TỔNG CÔNG TRÌNH · I_b / N_b</p>
                        <h3>{activeBuildingId ? activeBuildingId.slice(0, 8) : ''}…</h3>
                      </div>
                      <span className={`floor-risk-badge ${riskClass(states.risk_level)}`}>
                        {states.risk_level}
                      </span>
                    </header>
                    <dl className="floor-metric-grid">
                      <div><dt>Population (N)</dt><dd>{formatNumber(states.population)}</dd></div>
                      <div><dt>Susceptible (S)</dt><dd>{formatNumber(states.susceptible)}</dd></div>
                      <div><dt>Infected (I)</dt><dd>{formatNumber(states.infected)}</dd></div>
                      <div><dt>Recovered (R)</dt><dd>{formatNumber(states.recovered)}</dd></div>
                      <div><dt>Infection ratio</dt><dd>{formatRatio(states.infection_ratio)}</dd></div>
                      <div><dt>Floor count</dt><dd>{states.floor_count}</dd></div>
                    </dl>
                    <p className="floor-explorer-hint">
                      Risk công trình tính từ aggregate I_b/N_b, không lấy trung bình risk các tầng.
                    </p>
                  </section>

                  {states.data.length === 0 ? (
                    <p className="floor-explorer-note">Công trình này không có floor results tại step này.</p>
                  ) : (
                    <section className="floor-stack" aria-label="Danh sách tầng">
                      <header className="floor-stack-header">
                        <h3>Các tầng · trên → dưới</h3>
                        <small>Thresholds: {states.thresholds.source} · {states.thresholds.version}</small>
                      </header>
                      <div className="floor-stack-list">
                        {stackFloors.map((floor) => {
                          const risk = getFloorDisplayRisk(floor)
                          const selected = floor.floor_id === selectedFloorId
                          return (
                            <button
                              key={floor.floor_id}
                              type="button"
                              className={`floor-stack-row${selected ? ' is-selected' : ''} ${riskClass(risk)}`}
                              aria-pressed={selected}
                              onClick={() => onSelectFloor(floor.building_id, floor.floor_id)}
                            >
                              <span className="floor-stack-title">
                                <strong>{formatFloorLabel(floor)}</strong>
                                <small>floor_number {floor.floor_number} · {floor.kind}</small>
                              </span>
                              <span className="floor-stack-metrics">
                                <span>N <strong>{formatNumber(floor.population)}</strong></span>
                                <span>S <strong>{formatNumber(floor.susceptible)}</strong></span>
                                <span>I <strong>{formatNumber(floor.infected)}</strong></span>
                                <span>R <strong>{formatNumber(floor.recovered)}</strong></span>
                              </span>
                              <span className={`floor-risk-badge ${riskClass(risk)}`}>
                                {risk} · {formatRatio(floor.infection_ratio)}
                              </span>
                            </button>
                          )
                        })}
                      </div>
                    </section>
                  )}

                  <section className="floor-detail" aria-label="Chi tiết tầng đang chọn">
                    {selectedFloor ? (
                      <>
                        <header>
                          <div>
                            <p className="floor-summary-label">TẦNG ĐANG CHỌN</p>
                            <h3>{formatFloorLabel(selectedFloor)}</h3>
                          </div>
                          <span className={`floor-risk-badge ${riskClass(selectedFloorRisk)}`}>
                            {selectedFloorRisk}
                          </span>
                        </header>
                        <dl className="floor-detail-fields">
                          <div><dt>Floor ID</dt><dd>{selectedFloor.floor_id}</dd></div>
                          <div><dt>Building ID</dt><dd>{selectedFloor.building_id}</dd></div>
                          <div><dt>floor_number / kind</dt><dd>{selectedFloor.floor_number} · {selectedFloor.kind}</dd></div>
                          <div><dt>Population (N_f)</dt><dd>{formatNumber(selectedFloor.population)}</dd></div>
                          <div><dt>Susceptible (S)</dt><dd>{formatNumber(selectedFloor.susceptible)}</dd></div>
                          <div><dt>Infected (I)</dt><dd>{formatNumber(selectedFloor.infected)}</dd></div>
                          <div><dt>Recovered (R)</dt><dd>{formatNumber(selectedFloor.recovered)}</dd></div>
                          <div><dt>Infection ratio</dt><dd>{formatRatio(selectedFloor.infection_ratio)}</dd></div>
                          <div><dt>Risk</dt><dd>{selectedFloor.risk_level}</dd></div>
                          <div><dt>Population snapshot</dt><dd>v{selectedFloor.population_version} · {selectedFloor.verification_status}</dd></div>
                        </dl>
                        {selectedFloor.unclassified_reason && (
                          <p className="floor-explorer-hint">
                            Lý do unclassified: {selectedFloor.unclassified_reason}
                          </p>
                        )}
                      </>
                    ) : (
                      <p className="floor-explorer-note">
                        Chọn một tầng trong danh sách hoặc trên bản đồ để xem chi tiết.
                      </p>
                    )}
                  </section>
                </>
              )}
              {!listLoading && !listError && groups.length === 0 && (
                <p className="floor-explorer-note">
                  Run floor mode này không có floor results ở step {timeStep}.
                </p>
              )}
              <p className="floor-explorer-hint">
                Không cần LOD3: panel và stacked levels đọc từ floor results API. Model LOD3 chỉ là
                lớp hiển thị, không phải nguồn population.
              </p>
            </>
          )}
        </div>
      )}
    </aside>
  )
}

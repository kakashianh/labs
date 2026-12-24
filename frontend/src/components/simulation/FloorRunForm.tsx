import { useEffect, useMemo, useRef, useState } from 'react'
import {
  assessFloorEligibility,
  buildFloorRunPayload,
  fetchBuildingFloors,
  formatCount,
  initializeFloorRun,
  mapFloorRunError,
  runFloorSimulation,
  type FloorEligibility,
  type FloorSeedDraft,
} from '../../services/floor-run.ts'

interface FloorRunFormProps {
  selectedBuildingIds: string[]
  onRunCreated: (simulationId: string) => Promise<void>
  disabled?: boolean
}

interface FloorRunConfig {
  beta: number
  gamma: number
  dt: number
  steps: number
}

const DEFAULT_CONFIG: FloorRunConfig = { beta: 0.3, gamma: 0.1, dt: 0.1, steps: 10 }

const REASON_LABELS: Record<string, string> = {
  missing_floor_data: 'Chưa có dữ liệu tầng',
  unverified_floor_data: 'Snapshot chưa verify',
  rejected_floor_data: 'Có tầng bị reject',
  floor_population_mismatch: 'Tổng tầng ≠ population',
}

export default function FloorRunForm({ selectedBuildingIds, onRunCreated, disabled = false }: FloorRunFormProps) {
  const [eligibility, setEligibility] = useState<Record<string, FloorEligibility>>({})
  const [loadingIds, setLoadingIds] = useState<string[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [seeds, setSeeds] = useState<Record<string, FloorSeedDraft>>({})
  const [config, setConfig] = useState<FloorRunConfig>(DEFAULT_CONFIG)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [createdId, setCreatedId] = useState<string | null>(null)
  const loadController = useRef<AbortController | null>(null)

  const buildingKey = selectedBuildingIds.join(',')

  useEffect(() => {
    loadController.current?.abort()
    const controller = new AbortController()
    loadController.current = controller
    setLoadError(null)

    const ids = buildingKey === '' ? [] : buildingKey.split(',')
    setLoadingIds(ids)

    void Promise.all(
      ids.map(async (id) => {
        const response = await fetchBuildingFloors(id, controller.signal)
        return assessFloorEligibility(id, response)
      }),
    )
      .then((results) => {
        if (controller.signal.aborted) return
        const next: Record<string, FloorEligibility> = {}
        const nextSeeds: Record<string, FloorSeedDraft> = {}
        for (const result of results) {
          next[result.building_id] = result
          for (const floor of result.floors) {
            nextSeeds[floor.floor_id] = seeds[floor.floor_id] ?? { infected: '0', recovered: '0' }
          }
        }
        setEligibility(next)
        setSeeds(nextSeeds)
        setLoadingIds([])
      })
      .catch((requestError) => {
        if (controller.signal.aborted) return
        setEligibility({})
        setLoadingIds([])
        setLoadError(requestError instanceof Error ? requestError.message : 'Không thể tải dữ liệu tầng.')
      })
    // `seeds` is intentionally read once: switching buildings keeps previously typed seeds.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [buildingKey])

  useEffect(() => () => loadController.current?.abort(), [])

  const eligibleBuildings = useMemo(
    () => Object.values(eligibility).filter((item) => item.eligible),
    [eligibility],
  )

  const updateSeed = (floorId: string, field: keyof FloorSeedDraft, value: string) => {
    setSeeds((current) => ({
      ...current,
      [floorId]: { ...(current[floorId] ?? { infected: '0', recovered: '0' }), [field]: value },
    }))
  }

  const updateConfig = (field: keyof FloorRunConfig, value: string) => {
    setConfig((current) => ({ ...current, [field]: value === '' ? Number.NaN : Number(value) }))
  }

  const handleCreate = async () => {
    setError(null)
    setCreatedId(null)

    if (
      !Number.isFinite(config.beta) || config.beta < 0 ||
      !Number.isFinite(config.gamma) || config.gamma < 0 ||
      !Number.isFinite(config.dt) || config.dt <= 0 ||
      !Number.isInteger(config.steps) || config.steps < 1
    ) {
      setError('Tham số SIR không hợp lệ: beta/gamma không âm, dt > 0 và steps là số nguyên dương.')
      return
    }

    if (eligibleBuildings.length === 0) {
      setError('Không có building nào đủ điều kiện floor mode (cần floor data đã verify cho mọi tầng).')
      return
    }

    setSubmitting(true)
    try {
      const payload = buildFloorRunPayload(eligibleBuildings, seeds, crypto.randomUUID())
      const initialized = await initializeFloorRun(payload)
      await runFloorSimulation(initialized.simulation_id, {
        beta: config.beta,
        gamma: config.gamma,
        dt: config.dt,
        steps: config.steps,
      })
      setCreatedId(initialized.simulation_id)
      await onRunCreated(initialized.simulation_id)
    } catch (requestError) {
      setError(mapFloorRunError(requestError))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section className="spatial-floor-run" aria-label="Khởi tạo floor-mode SIR mới">
      <p className="spatial-launch-hint">
        Floor mode: dân số từng tầng lấy từ snapshot đã verify (chỉ đọc). Bạn nhập ca nhiễm/hồi phục ban đầu cho từng tầng.
      </p>
      {loadError && <p className="spatial-error" role="alert">{loadError}</p>}
      {selectedBuildingIds.length === 0 && (
        <p className="spatial-launch-hint">Chọn building trên bản đồ để bắt đầu.</p>
      )}

      {selectedBuildingIds.map((id) => {
        if (loadingIds.includes(id)) {
          return (
            <fieldset className="spatial-launch-building" key={id}>
              <legend>{id}</legend>
              <p className="spatial-launch-hint">Đang tải dữ liệu tầng…</p>
            </fieldset>
          )
        }

        const item = eligibility[id]
        if (!item) return null

        return (
          <fieldset className={`spatial-launch-building${item.eligible ? '' : ' is-ineligible'}`} key={id}>
            <legend>{id}</legend>
            {!item.eligible && (
              <p className="spatial-floor-badge" role="status">
                ✕ {REASON_LABELS[item.reason ?? ''] ?? item.reason ?? 'Không đủ điều kiện floor mode'}
              </p>
            )}
            {item.eligible && (
              <>
                <div className="spatial-floor-summary">
                  <span>Population (tổng tầng): <strong>{formatCount(item.building_population)}</strong></span>
                  <span>{item.floors.length} tầng · snapshot verified</span>
                </div>
                {item.floors.map((floor) => {
                  const draft = seeds[floor.floor_id] ?? { infected: '0', recovered: '0' }
                  return (
                    <div className="spatial-floor-row" key={floor.floor_id}>
                      <span className="spatial-floor-label" title={`floor ${floor.floor_number} · snapshot v${floor.population_version}`}>
                        {floor.label} · N {formatCount(floor.population ?? 0)}
                      </span>
                      <label>
                        Infected
                        <input
                          type="number"
                          min="0"
                          step="1"
                          value={draft.infected}
                          onChange={(event) => updateSeed(floor.floor_id, 'infected', event.currentTarget.value)}
                          disabled={submitting || disabled}
                        />
                      </label>
                      <label>
                        Recovered
                        <input
                          type="number"
                          min="0"
                          step="1"
                          value={draft.recovered}
                          onChange={(event) => updateSeed(floor.floor_id, 'recovered', event.currentTarget.value)}
                          disabled={submitting || disabled}
                        />
                      </label>
                    </div>
                  )
                })}
              </>
            )}
          </fieldset>
        )
      })}

      {eligibleBuildings.length > 0 && (
        <div className="spatial-launch-config">
          <label>Beta<input type="number" min="0" step="any" value={config.beta} onChange={(event) => updateConfig('beta', event.currentTarget.value)} disabled={submitting || disabled} /></label>
          <label>Gamma<input type="number" min="0" step="any" value={config.gamma} onChange={(event) => updateConfig('gamma', event.currentTarget.value)} disabled={submitting || disabled} /></label>
          <label>dt<input type="number" min="0.0001" step="any" value={config.dt} onChange={(event) => updateConfig('dt', event.currentTarget.value)} disabled={submitting || disabled} /></label>
          <label>Steps<input type="number" min="1" step="1" value={config.steps} onChange={(event) => updateConfig('steps', event.currentTarget.value)} disabled={submitting || disabled} /></label>
        </div>
      )}

      <button
        type="button"
        className="spatial-launch-submit"
        onClick={() => void handleCreate()}
        disabled={disabled || submitting || eligibleBuildings.length === 0}
      >
        {submitting ? 'Đang khởi tạo và chạy…' : `Khởi tạo & chạy floor mode (${eligibleBuildings.length} building)`}
      </button>
      {error && <p className="spatial-error" role="alert">{error}</p>}
      {createdId && <p className="spatial-launch-success">Run đã tạo: <code>{createdId}</code></p>}
      <small className="spatial-launch-hint">
        Không có lây nhiễm giữa các tầng/building trong floor mode (baseline local-only); radius không dùng.
      </small>
    </section>
  )
}

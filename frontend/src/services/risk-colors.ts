import type { SpatialRiskThresholds } from './spatial-simulation.ts'

// Discrete infection-ratio buckets instead of a continuous HSL gradient.
// Rationale (24/12/2026): Cesium 1.147 renders the continuous HSL colors with a
// strong hue shift (teal rgb(23,232,210) ends up sky-blue rgb(63,191,220) in the
// framebuffer), so mid-range ratios looked "uncolored". The discrete palette
// reuses the same hues as the risk_level mode, which renders with acceptable
// fidelity (verified: red #ef4444 keeps its hue in the framebuffer).

export type RatioBucket = 'none' | 'low' | 'medium' | 'high'

export interface RatioBucketStyle {
  bucket: RatioBucket
  cssColor: string
  alpha: number
  label: string
}

const STYLES: Record<RatioBucket, { cssColor: string; alpha: number; label: string }> = {
  // 0 infected: keep the "blue = lower" end of the old gradient legend.
  none: { cssColor: '#3b82f6', alpha: 0.55, label: '0% · không có ca nhiễm' },
  low: { cssColor: '#22c55e', alpha: 0.72, label: '> 0% → ngưỡng thấp' },
  medium: { cssColor: '#f59e0b', alpha: 0.78, label: 'ngưỡng thấp → ngưỡng trung bình' },
  high: { cssColor: '#ef4444', alpha: 0.82, label: 'trên ngưỡng trung bình' },
}

/**
 * Bucket an infection ratio using the run's risk thresholds (risk-v1 snapshot).
 * Clamps out-of-range input; null/undefined/NaN maps to "none" because the
 * backend reports null ratio when N = 0 (nothing to color as infection).
 */
export function ratioBucketFor(
  infectionRatio: number | null | undefined,
  thresholds: Pick<SpatialRiskThresholds, 'risk_low_max' | 'risk_medium_max'>,
): RatioBucket {
  if (infectionRatio === null || infectionRatio === undefined || !Number.isFinite(infectionRatio)) {
    return 'none'
  }
  const ratio = Math.max(0, Math.min(1, infectionRatio))
  if (ratio <= 0) return 'none'
  if (ratio <= thresholds.risk_low_max) return 'low'
  if (ratio <= thresholds.risk_medium_max) return 'medium'
  return 'high'
}

export function ratioBucketStyle(
  infectionRatio: number | null | undefined,
  thresholds: Pick<SpatialRiskThresholds, 'risk_low_max' | 'risk_medium_max'>,
): RatioBucketStyle {
  const bucket = ratioBucketFor(infectionRatio, thresholds)
  return { bucket, ...STYLES[bucket] }
}

export const RATIO_BUCKET_LEGEND: RatioBucketStyle[] = (
  ['none', 'low', 'medium', 'high'] as RatioBucket[]
).map((bucket) => ({ bucket, ...STYLES[bucket] }))

import assert from 'node:assert/strict'
import test from 'node:test'
import { RATIO_BUCKET_LEGEND, ratioBucketFor, ratioBucketStyle } from './risk-colors.ts'

const thresholds = { risk_low_max: 0.05, risk_medium_max: 0.15 }

test('buckets the infection ratio against the run thresholds', () => {
  assert.equal(ratioBucketFor(0, thresholds), 'none')
  assert.equal(ratioBucketFor(0.0499, thresholds), 'low')
  assert.equal(ratioBucketFor(0.05, thresholds), 'low')
  assert.equal(ratioBucketFor(0.0501, thresholds), 'medium')
  assert.equal(ratioBucketFor(0.1499, thresholds), 'medium')
  assert.equal(ratioBucketFor(0.15, thresholds), 'medium')
  assert.equal(ratioBucketFor(0.1501, thresholds), 'high')
  assert.equal(ratioBucketFor(1, thresholds), 'high')
})

test('maps null, undefined, NaN and out-of-range values safely', () => {
  assert.equal(ratioBucketFor(null, thresholds), 'none')
  assert.equal(ratioBucketFor(undefined, thresholds), 'none')
  assert.equal(ratioBucketFor(Number.NaN, thresholds), 'none')
  assert.equal(ratioBucketFor(-0.2, thresholds), 'none')
  assert.equal(ratioBucketFor(1.5, thresholds), 'high')
})

test('bucket styles use the risk palette hues that survive Cesium rendering', () => {
  const high = ratioBucketStyle(0.231, thresholds)
  assert.equal(high.bucket, 'high')
  assert.equal(high.cssColor, '#ef4444')
  assert.equal(high.alpha, 0.82)

  const none = ratioBucketStyle(0, thresholds)
  assert.equal(none.cssColor, '#3b82f6')
  assert.equal(none.alpha, 0.55)
})

test('legend covers exactly the four buckets in display order', () => {
  assert.deepEqual(
    RATIO_BUCKET_LEGEND.map((item) => item.bucket),
    ['none', 'low', 'medium', 'high'],
  )
  assert.deepEqual(
    RATIO_BUCKET_LEGEND.map((item) => item.cssColor),
    ['#3b82f6', '#22c55e', '#f59e0b', '#ef4444'],
  )
})

test('works with custom thresholds from the threshold snapshot', () => {
  const custom = { risk_low_max: 0.02, risk_medium_max: 0.1 }
  assert.equal(ratioBucketFor(0.03, custom), 'medium')
  assert.equal(ratioBucketFor(0.0199, custom), 'low')
})

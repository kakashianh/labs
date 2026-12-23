/**
 * P3-01D: LOD model asset metadata from the backend.
 * GET /api/v1/models — all assets in the study area (the table is tiny, so one
 * request is enough; per-building queries exist at
 * /api/v1/buildings/{id}/models when needed).
 */
import { getJson } from './api-client'

export interface ModelAsset {
  building_id: string
  id: string
  lod_level: number
  format: 'glb' | 'gltf' | 'cityjson'
  asset_uri: string
  source_type: string
  source_reference: string
  source_crs: string
  model_transform: {
    anchor?: { lon: number; lat: number; e: number; n: number; ground_z: number }
    axes?: string
    note?: string
  } | null
  version: number
  validation_status: 'pending' | 'validated' | 'rejected'
  license: string
  attribution: string
  known_limitations: string | null
}

export async function fetchAllModelAssets(signal?: AbortSignal): Promise<ModelAsset[]> {
  const body = await getJson<{ data: ModelAsset[] }>('/api/v1/models', signal)
  return body.data
}
